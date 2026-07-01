# LangGraph Production Agent: Critical Cautions, Anti-Patterns & Breaking Changes (2026)

> **Scope:** LangGraph v1.x + LangChain v1.x + LangSmith + langchain-anthropic + FAISS, as of June 2026. Prioritized by blast radius — items at the top silently corrupt production; items lower down require conscious trade-off decisions.

***

## Priority Legend

- 🔴 **CRITICAL** — Silent data corruption or hard errors in production; no warning issued
- 🟠 **HIGH** — Breaks the feature in a reproducible, diagnosable way
- 🟡 **MEDIUM** — Degrades quality or reliability; needs active mitigation
- 🔵 **LOW / CONTESTED** — Methodological disagreements; evidence thin or domain-specific

***

## SECTION 1: `interrupt()` / `Command(resume)` Semantics — The Re-Execution Family

### 🔴 CAUTION 1: The Entire Node Re-Executes on Resume — Not Just Code After `interrupt()`

**What happens.** When a graph is resumed after `interrupt()`, LangGraph re-runs the **entire node function** from line 1, not from the line after `interrupt()`. Any non-idempotent side effects placed before the `interrupt()` call — DB writes, API calls, audit-log creation, `random` calls, `datetime.now()` — will execute a second time with potentially different results.[^1][^2]

**Source.** Official LangGraph docs and the community cheatsheet both document this as the fundamental execution model, not a bug.[^2][^1]

**What to do.** Place all side-effectful code either (a) in a **separate node** that runs before the HITL node so it is checkpointed at the node boundary, or (b) strictly after the `interrupt()` call. Treat every line before `interrupt()` as if it will run twice.[^3][^4]

***

### 🔴 CAUTION 2: `@task` Caching Silently Breaks When Deploying via LangGraph API Server

**What happens.** The `@task` decorator promises durable execution — caching results so non-deterministic code does not re-execute after `interrupt()`. This works when the graph is compiled with an explicit compile-time checkpointer (`builder.compile(checkpointer=MemorySaver())`). However, the LangGraph API server (including `langgraph dev`) **rejects** a compile-time checkpointer and injects its own at runtime. The `schedule_task()` function in `langgraph/pregel/_runner.py` reads cached task writes from `Pregel.checkpointer`, which is bound at compile time and is `None` when runtime injection is used. The runtime-injected checkpointer is invisible to task-level caching. No error is raised — the task simply re-executes, producing inconsistent state.[^5][^6]

**Source.** Detailed source-code investigation by a practitioner, with GitHub issues #6559 and #5790 filed with the LangGraph team.[^5]

**⚠️ Evidence quality.** This was reproduced and documented in December 2025; the LangGraph team has been notified. As of June 2026, status of the upstream fix is **not confirmed** — verify against current releases before shipping.

**What to do.** Do not rely on `@task` for durable caching inside `StateGraph` nodes when deploying to the managed API server. Use the **separate-nodes pattern**: put the non-deterministic work in a dedicated node before the interrupt node. Alternatively, use `@entrypoint` (Functional API) with a compile-time checkpointer in a self-hosted deployment. If using the API server and you need `@task`, file a test case against the current server version.[^5]

***

### 🔴 CAUTION 3: Conditional `interrupt()` Calls Cause Index Mismatches on Resume

**What happens.** LangGraph matches `Command(resume=...)` values to `interrupt()` calls by **positional index** within the node's execution in the current task. If a node conditionally skips an `interrupt()` on the first run (e.g., based on age or a state flag) but calls it on resume, the resume values are applied to the wrong interrupt by index, silently wiring the wrong human input to the wrong decision point.[^7][^2]

**Source.** Documented in official LangGraph interrupt docs and a community tutorial series that specifically diagnosed the "index mismatch" failure mode.[^7][^1]

**What to do.** Keep interrupt-containing nodes **structurally static** — do not add, remove, or reorder `interrupt()` calls based on runtime conditions within a single node. If branching is required, use separate nodes with conditional edges rather than conditional interrupts inside one node.[^2]

***

### 🟠 CAUTION 4: Multi-Interrupt Node Ordering in Multi-Agent / Subgraph Contexts

**What happens.** In multi-agent architectures with subgraphs, when a subgraph is interrupted and resumed, the positional interrupt list is **scoped to the specific task executing the node**. Using `create_react_agent` (pre-v1) without `version="v2"` means tool calls share a single `ToolNode` invocation: if one tool interrupts, all tools in the same node run again on resume, including those that already completed. The `version="v2"` flag was introduced to execute each tool call in a separate `ToolNode` instance and store results for non-interrupted tools.[^8]

**What to do.** If using the now-deprecated `create_react_agent` from LangGraph (see Caution 8), pass `version="v2"`. If migrated to `langchain.agents.create_agent`, verify the equivalent behavior in the new middleware system.[^9][^8]

***

### 🟡 CAUTION 5: `recursion_limit` Consumed Across Resume Invocations in Long HITL Loops

**What happens.** LangGraph's `recursion_limit` counts supersteps per invoke call. In a bounded-revision loop, each `Command(resume=...)` invocation starts a new call with a reset counter — so the recursion limit is less dangerous across HITL boundaries than within a single run. However, within a single run (e.g., a revise loop before reaching `interrupt()`), a tight loop that does not converge will hit `GraphRecursionError` rather than exiting gracefully. The LangGraph team has noted there is **no official way to reset or increment the recursion counter mid-run after HITL**; it is a fixed configuration.[^10][^11]

**What to do.** For bounded revise loops, use an explicit counter in state (e.g., `revision_count: int`) with a conditional edge that exits the loop after N iterations. Do not rely on `recursion_limit` as your exit condition — it provides no structured error recovery and conflates "ran out of budget" with "bug."[^10][^2]

***

## SECTION 2: Anthropic Extended Thinking — Coupling to Temperature and `with_structured_output`

### 🔴 CAUTION 6: Extended Thinking Requires `temperature=1` — Hard API Error on Any Other Value

**What happens.** Anthropic's API enforces that when extended thinking is enabled, `temperature` **must be exactly 1**. Any other value — including the common default of `temperature=0` used for determinism — returns a `BadRequestError: temperature may only be set to 1 when thinking is enabled`.[^12][^13]

This conflicts directly with the standard pattern for LLM-as-judge graders, which conventionally set `temperature=0` for reproducibility. If you enable thinking on your judge model, you cannot also set `temperature=0`.

**Source.** Confirmed via multiple integrations (LiteLLM, LangChain AWS, direct API).[^13][^12]

**What to do.** Never pass `temperature` to a `ChatAnthropic` instance with `thinking` enabled. Remove `temperature` from the constructor. If you need the judge to be as deterministic as possible, use a non-thinking model for the grading step; do not combine thinking + temperature override.[^13]

***

### 🔴 CAUTION 7: `with_structured_output` Is Incompatible with Extended Thinking — Silent Fallback to `OutputParserException`

**What happens.** LangChain's `with_structured_output` for Anthropic models relies on **forced tool calling** (`tool_choice: "any"` or `tool_choice: "tool"`). The Anthropic API prohibits forced tool calling when thinking is enabled — only `tool_choice: "auto"` or `tool_choice: "none"` are allowed. Attempting it on Claude 3.7+ with thinking enabled raises a warning and, when Claude chooses not to emit a tool call, raises `OutputParserException` at runtime (not at construction time). This affects any node in your graph that uses thinking + structured output together — such as an LLM-as-judge node that also uses reasoning.[^14][^15]

**Source.** Patch commit `3b066dc` in `langchain-ai/langchain` explicitly documents the incompatibility and changes the behavior from immediate `BadRequestError` to a warning + conditional `OutputParserException`.[^15]

**⚠️ Evidence quality.** The patch was merged in February 2025. Verify the exact behavior against your current `langchain-anthropic` version — it may have been updated since.

**What to do.** Never combine `thinking` and `with_structured_output` on the same model instance. For the LLM-as-judge grounding check specifically: either (a) use a dedicated non-thinking model instance for structured scoring, (b) use JSON mode via prompt engineering without forced tool calling, or (c) call a separate `ChatAnthropic` instance without `thinking` for the grading step after the main reasoning step.[^16][^14]

***

### 🔴 CAUTION 8: Claude Opus 4.7+ Removes `budget_tokens`, `temperature`, `top_p`, `top_k` — Returns 400

**What happens.** Claude Opus 4.7 (released April 16, 2026) introduced three hard-breaking API changes: (1) passing `temperature`, `top_p`, or `top_k` at any non-default value now returns a `400` error immediately; (2) `thinking: {"type": "enabled", "budget_tokens": N}` is removed — use `thinking: {"type": "adaptive"}` with `output_config.effort`; (3) thinking content is hidden by default (`thinking.display` defaults to `"omitted"`), causing streaming products to show a long silent pause.[^17][^18][^19]

Claude Opus 4.8 (released May 28, 2026) further removes `budget_tokens` entirely — passing it returns a 400.[^20]

**Source.** Confirmed in Anthropic's official release notes and migration guide.[^19][^21][^17]

**What to do.** Before upgrading model IDs: (1) `grep -r "temperature" .` and `grep -r "budget_tokens" .` in your codebase; (2) switch to `thinking: {"type": "adaptive"}` + `output_config: {"effort": "high"}`; (3) add `"display": "summarized"` if you surface reasoning to users. These are **silent 400 errors in production** if not caught during migration.[^19]

***

### 🟠 CAUTION 9: `with_structured_output` Method Parameter Churn — `function_calling` vs `json_schema` vs `tool_calling`

**What happens.** The `method` parameter of `with_structured_output` has accumulated multiple aliases that vary by provider and version: `"function_calling"`, `"tool_calling"`, `"json_schema"`, `"json_mode"`. For `langchain-anthropic`, the implementation routes through forced tool calling regardless of the `method` string, which means all string values that trigger tool calling are blocked when thinking is enabled. The default and alias behavior is not consistently documented across provider packages.[^22][^23]

Separately, LangChain v1.1.0 introduced `ProviderStrategy` for inferred structured output from model profiles, which may override the explicit `method` parameter in contexts using the new `create_agent` middleware.[^24]

**What to do.** Always explicitly specify `method` and verify the resulting API call in LangSmith traces. Do not assume a `method` string that works in one provider package works identically in another. For Anthropic: if not using thinking, `"tool_calling"` is reliable; if using thinking, avoid `with_structured_output` entirely.[^14]

***

## SECTION 3: LangGraph v1 Migration Breaking Changes

### 🟠 CAUTION 10: `create_react_agent` Deprecated in LangGraph v1.0 — Removed in v2.0

**What happens.** LangGraph v1.0 (released October 20, 2025) deprecates `langgraph.prebuilt.create_react_agent` in favor of `langchain.agents.create_agent`. A `LangGraphDeprecatedSinceV10` warning is emitted at import and construction time. Scheduled removal is at LangGraph v2.0.[^25][^9]

The new `create_agent` differs meaningfully: it uses a middleware system (vs. the old graph node system), `HumanInterruptConfig` is renamed to `langchain.agents.middleware.human_in_the_loop.InterruptOnConfig`, and `AgentState` / `AgentStatePydantic` are replaced by a unified `langchain.agents.AgentState`.[^9]

Community reports note that advanced state rewriting patterns available in `create_react_agent` (passing a function of state to the prompt) are **not directly available** in the new `create_agent` API as of early 2026.[^26]

**What to do.** Migrate to `langchain.agents.create_agent`. For any custom state-rewriting prompt patterns, check the LangChain forum thread or open a feature request; the middleware architecture may require a different approach.[^26]

***

### 🟠 CAUTION 11: `langgraph-checkpoint` Package Breaking Changes Break Existing Serialized State

**What happens.** Upgrading `langgraph-checkpoint` from 2.0.26 to 2.1.0 broke existing code with `ValueError: Checkpointer requires one or more of the following 'configurable' keys` for users of `MemorySaver`. Separately, `langgraph-checkpoint-postgres` 2.0.22+ introduced a serialization change where non-JSON objects in checkpoint metadata (previously handled by `JsonPlus`) began failing.[^27][^28]

The LangGraph v0.4 JS changelog also notes breaking removal of `writes` from checkpoints, requiring checkpointer package upgrades.[^29]

**What to do.** Pin checkpointer packages separately from the main `langgraph` package in `requirements.txt`/`pyproject.toml`. Before upgrading, test with a snapshot of existing checkpointed thread state — not just clean-start tests — since breakage manifests on existing threads, not new ones. Python 3.9 support is also dropped in LangGraph/LangChain v1.0 (requires Python 3.10+).[^9]

***

### 🟡 CAUTION 12: `durability` Property Supersedes `checkpoint_during` — Behavior Changes

**What happens.** LangGraph v0.4 (JS) and equivalent Python changes added a `durability` property with values `"sync"`, `"async"`, and `"exit"`. The old `checkpointDuring` boolean is superseded. The behavior of `"exit"` mode — only persisting when the graph exits — means a crash mid-graph will **not have an intermediate checkpoint to resume from**.[^30][^29]

**What to do.** For critical production paths (HITL approval workflows, file-write tools, Perplexity API calls with side effects), use `durability="sync"`. Reserve `"exit"` for batch/reporting jobs where a full re-run on failure is acceptable.[^30]

***

## SECTION 4: LangSmith LLM-as-Judge — Failure Modes and Anti-Patterns

### 🟠 CAUTION 13: Judge Score Variance Is Non-Trivial Even at `temperature=0` — Anthropic Models Especially

**What happens.** A 2026 peer-reviewed study (arxiv:2603.04417) evaluating five production LLM judge models finds that despite conventional expectations, setting `temperature=0` does not guarantee score stability. GPT-4o and Gemini show improved stability at lower temperatures, but **Anthropic models (Claude Haiku 4.5, Claude Sonnet 4.5) show limited or inconsistent improvements from temperature reduction** — completeness scoring shows the largest fluctuations. Cross-model comparisons reveal systematic differences in strictness, meaning a judge swap changes scores even on identical inputs.[^31]

**Source.** Peer-reviewed arxiv study on enterprise RAG evaluation data, published February 2026.[^31]

**What to do.** Do not use a single judge invocation as a binary pass/fail gate. Run judges in triplicate and take majority vote. Monitor judge score distributions over time in LangSmith — a shift in distribution is often a judge drift issue, not a system quality change. Never swap judge models mid-experiment without re-baselining the entire evaluation suite.[^31]

***

### 🟠 CAUTION 14: Label Leakage — Reference Output Exposed to Both Generator and Judge

**What happens.** In offline LangSmith evaluations, the evaluator receives `inputs`, `outputs`, and `reference_outputs`. If the same model generates the answer *and* sees the reference in the grading context (or if the reference is included in a few-shot example injected into the judge prompt), the judge may learn to grade highly when the output matches tokens from the reference, independent of actual correctness. This is especially problematic if the same dataset is used for both few-shot selection and evaluation.[^32][^33]

LangSmith's few-shot corrections feature inserts human-corrected examples into the judge prompt — these examples include both the original output and the corrected score, creating a risk of reference contamination if not partitioned carefully.[^33]

**What to do.** Maintain a strict train/eval split in your corrections dataset. Do not allow few-shot examples to be drawn from the same examples being evaluated in the current experiment. For reference-free metrics (conciseness, safety), explicitly remove `reference_outputs` from the evaluator's variable mapping.[^32]

***

### 🟠 CAUTION 15: LangSmith Online Evaluator Token Cost Surge After v0.3.78 — Steps Feature

**What happens.** LangSmith 0.3.78 introduced a "steps" feature that includes intermediate messages (tool calls, tool results) in the traced output passed to online evaluators. If your evaluator's input mapping uses the full `output` object rather than `output.content`, token usage for each evaluator invocation can increase dramatically. This is a silent cost increase — no deprecation warning, no prior rate-limit alert.[^34]

**What to do.** For evaluators that only need the final model response (e.g., style/intent classifiers, grounding checks), change the input mapping to `output.content` instead of the full output object. For evaluators that need tool information, reduce sampling rate. Set cost alerts in LangSmith before deploying online evaluators to production traffic.[^34]

***

### 🟡 CAUTION 16: Position Bias in Pairwise LLM Judges — Affects A/B Comparison Experiments

**What happens.** A systematic study published in IJCNLP-2025 Proceedings finds that LLM judges in pairwise and list-wise comparison settings exhibit statistically significant position bias — the item presented first or in the "A" position tends to score higher independent of content quality.[^35]

**Source.** ACL Anthology, IJCNLP-2025.[^35]

**What to do.** For A/B evaluation experiments in LangSmith that compare two model outputs head-to-head, randomize presentation order and run both orderings. Aggregate results to cancel out position bias before drawing conclusions.

***

### 🟡 CAUTION 17: LLM Judge Metric Misuse — Grounding Score ≠ Factual Accuracy

**What happens.** LangSmith's built-in "grounding" evaluator and similar templates score whether an output is grounded in the provided context. This is **not the same as factual correctness** — a response can be fully grounded in retrieved documents that themselves are incorrect, outdated, or hallucinated by an upstream process. When used as the sole quality gate in a RAG + LLM-as-judge architecture, this creates a false sense of safety: the judge says "grounded" but the user receives wrong information.[^36][^37]

**What to do.** Use grounding score as a necessary but not sufficient condition. Add a separate factual accuracy evaluator on a human-verified dataset for the domain in question. Treat grounding checks as a hallucination filter, not a correctness guarantee.[^36]

***

## SECTION 5: FAISS RAG Layer — Anti-Patterns and Threshold Pitfalls

### 🟠 CAUTION 18: FAISS `score_threshold` Semantic Inversion — L2 Distance vs. Similarity

**What happens.** FAISS returns raw distances (L2 or inner product). The score direction is **metric-dependent**: for L2 distance, lower scores = more similar; for `DistanceStrategy.MAX_INNER_PRODUCT`, higher scores = more similar. The `score_threshold` parameter in `as_retriever(search_type="similarity_score_threshold", search_kwargs={"score_threshold": X})` filters using `similarity >= threshold`, but when the underlying index uses L2 distance and no custom `relevance_score_fn`, this comparison may be applied to raw distance values — effectively keeping the most *dissimilar* results above a high threshold.[^38][^39][^40]

GitHub issue #21419 documents a related double-filtering bug where the threshold is applied once before and once after `relevance_score_fn`, which can produce inconsistent results.[^38]

**What to do.** Always use `similarity_search_with_relevance_scores()` (which normalizes to 0–1) rather than raw `similarity_search_with_score()` for threshold filtering. Explicitly set `distance_strategy` when creating the FAISS index. After any index rebuild with new documents, re-validate thresholds with representative benchmark queries — score distributions shift with corpus size and embedding model changes.[^41]

***

### 🟡 CAUTION 19: FAISS Index Staleness in Long-Running Production Agents

**What happens.** FAISS indices are in-memory and static once built. In a production agent that accumulates new document chunks over time (e.g., appending tool outputs or file-write results to the knowledge base), the FAISS index does not automatically update. A retrieval-grounding check against a stale index may fail to find recently added relevant context, causing the judge to incorrectly flag a valid answer as ungrounded.[^41]

**What to do.** For append-heavy use cases, consider switching to a vector database that supports real-time upserts (e.g., Postgres with pgvector, Qdrant). If FAISS is required, implement explicit index rebuild triggers after write operations and version-stamp the index alongside document metadata.[^41]

***

### 🟡 CAUTION 20: Retrieval Thresholding — Docs vs. Practitioners Diverge

**What happens.** Official LangChain docs treat `score_threshold` as a first-class feature with simple configuration. Practitioners report that a static threshold calibrated against test data frequently fails in production because (a) threshold values are embedding-model-specific and must be recalibrated when switching models, (b) FAISS score distributions shift when documents are added or removed, and (c) an overly strict threshold returns zero documents with no fallback, silently sending empty context to the LLM.[^41]

**Methodological disagreement.** The docs advocate configuration-time threshold setting; practitioners advocate monitoring and automatic fallback.[^41]

**What to do.** Implement a fallback retrieval path: if `similarity_score_threshold` returns zero documents, fall back to top-k retrieval without threshold. Log zero-retrieval events in LangSmith as a signal for threshold recalibration.

***

## SECTION 6: Retry Policy and LangGraph Node Retries

### 🟡 CAUTION 21: `RetryPolicy` on Nodes Retries the Entire Node — Idempotency Required

**What happens.** LangGraph's `RetryPolicy` (configured per-node via `add_node(..., retry_policy=RetryPolicy(...))`) retries the full node on exception. Since nodes may contain LLM calls, file writes, or Perplexity API calls, a transient network error causing a retry will re-execute all of these. For a file-write tool, this can produce duplicate writes or corrupt partially written files.[^42][^43]

A PR merged in LangGraph 0.2.24 (`#2957`) adds state-modifying retry policies — allowing exception-specific state mutations before retrying — but this is an advanced pattern not widely documented.[^43]

**What to do.** Apply `RetryPolicy` only to nodes that are **fully idempotent**. For nodes containing file writes or Perplexity calls, design idempotency at the operation level (e.g., write to a temp path then atomically rename; use Perplexity idempotency keys). Use the state-modifying retry pattern from PR #2957 for recoverable error states (e.g., inject an error message into state before retrying a reasoning node).[^43]

***

### 🟡 CAUTION 22: LangGraph Retry vs. LangChain `.with_retry()` — Scope Confusion

**What happens.** `RetryPolicy` on a LangGraph node and LangChain's `.with_retry()` on a runnable operate at different scopes. Node-level retry wraps the entire node function. Runnable-level retry wraps only that model call. If both are configured, a failing LLM call can trigger both retry loops, leading to more API calls than intended and confusing trace structures in LangSmith.[^44][^45]

**What to do.** Pick one retry layer per call type. For LLM calls inside nodes, use `.with_retry()` on the model. For node-level infrastructure errors (DB timeouts, serialization failures), use `RetryPolicy`. Document which layer handles which error class explicitly.[^45]

***

## SECTION 7: LangSmith Tracing and Evaluation Infrastructure

### 🟡 CAUTION 23: Online Evaluators Run Asynchronously — Production Latency Impact Depends on Configuration

**What happens.** LangSmith online evaluators run on production traces asynchronously by default — they do not block the agent's response path. However, at high traffic volumes, the evaluator model itself can hit rate limits from the judge LLM provider, causing evaluator runs to queue or fail silently. The `max_concurrency` parameter on `aevaluate()` controls parallelism but is per-evaluation-run, not a production traffic cap.[^46][^45]

**What to do.** Set an explicit sampling rate (e.g., 10-20% of traces) on online evaluators. Use LangChain's `InMemoryRateLimiter` on the judge model to enforce client-side rate caps. Set up alerting when evaluator failure rates exceed a threshold.[^46][^45]

***

### 🟡 CAUTION 24: `InMemorySaver` in Production — Data Loss Guarantee

**What happens.** `InMemorySaver` stores checkpoint state in process memory. In any multi-process deployment (Gunicorn, Kubernetes pods), a restart or pod eviction destroys all thread state, making HITL workflows unresumable and causing silent loss of in-flight agent work. This is explicitly documented as "for experimentation only."[^47][^30]

**What to do.** Use `PostgresSaver` or `SqliteSaver` for any production deployment where HITL or cross-invocation memory is required. Pin `langgraph-checkpoint-postgres` version separately and test upgrades against existing thread snapshots.[^47][^30]

***

## Summary: Decision Table

| # | Severity | System | Issue | Fix in One Line |
|---|----------|--------|-------|----------------|
| 1 | 🔴 | LangGraph | Full node re-execution on interrupt resume | Side effects only after `interrupt()` or in a prior node |
| 2 | 🔴 | LangGraph | `@task` caching broken with API server runtime injection | Use separate nodes instead of `@task` inside HITL nodes |
| 3 | 🔴 | LangGraph | Conditional `interrupt()` causes index mismatch on resume | Keep interrupt-containing nodes structurally static |
| 4 | 🟠 | LangGraph | Multi-tool HITL: tools re-run without `version="v2"` | Use `version="v2"` or migrate to `create_agent` |
| 5 | 🟡 | LangGraph | Revise loop relies on `recursion_limit` for termination | Use explicit `revision_count` counter in state |
| 6 | 🔴 | langchain-anthropic | Thinking + `temperature≠1` → hard 400 error | Remove `temperature` from thinking-enabled instances |
| 7 | 🔴 | langchain-anthropic | `with_structured_output` + thinking → silent `OutputParserException` | Use separate non-thinking model for structured scoring |
| 8 | 🔴 | Anthropic API | Opus 4.7/4.8: `budget_tokens`, `temperature`, `top_k` removed | Migrate to adaptive thinking + `output_config.effort` |
| 9 | 🟠 | langchain-anthropic | `with_structured_output` method-string behavior varies by provider | Always explicitly specify `method`; verify in LangSmith traces |
| 10 | 🟠 | LangGraph v1 | `create_react_agent` deprecated; HITL types renamed | Migrate to `langchain.agents.create_agent` |
| 11 | 🟠 | langgraph-checkpoint | Minor version bumps break existing serialized state | Pin checkpoint packages; test with existing thread snapshots |
| 12 | 🟡 | LangGraph | `durability="exit"` loses in-flight work on crash | Use `durability="sync"` for HITL and tool-write paths |
| 13 | 🟠 | LangSmith | Judge score variance at `temperature=0` non-trivial for Anthropic models | Use majority-vote triplication for binary gates |
| 14 | 🟠 | LangSmith | Reference output leaked to judge via few-shot corrections dataset | Partition corrections dataset; remove reference from reference-free metrics |
| 15 | 🟠 | LangSmith | Token cost surge after v0.3.78 steps feature | Map evaluator inputs to `output.content`, not full `output` |
| 16 | 🟡 | LangSmith | Position bias in pairwise judge comparisons | Randomize ordering; run both orderings and aggregate |
| 17 | 🟡 | LangSmith | Grounding score ≠ factual accuracy | Add separate factual accuracy evaluator on human-verified data |
| 18 | 🟠 | FAISS | `score_threshold` semantic inversion by distance strategy | Use `similarity_search_with_relevance_scores()`; set `distance_strategy` explicitly |
| 19 | 🟡 | FAISS | Stale index misses recently written documents | Trigger explicit index rebuild after write operations |
| 20 | 🟡 | FAISS | Static threshold fails after corpus or model changes | Implement zero-result fallback; monitor threshold validity |
| 21 | 🟡 | LangGraph | `RetryPolicy` retries entire node including file writes | Apply only to idempotent nodes; use operation-level idempotency for writes |
| 22 | 🟡 | LangGraph | Dual retry (node `RetryPolicy` + runnable `.with_retry()`) causes redundant calls | Pick one retry layer per error class; document which handles what |
| 23 | 🟡 | LangSmith | Online evaluator rate limits silently queue or fail | Set sampling rate; use `InMemoryRateLimiter` on judge model |
| 24 | 🟡 | LangGraph | `InMemorySaver` destroys HITL state on restart | Use `PostgresSaver` in any multi-process production deployment |

***

## Areas Where Evidence Is Thin or Contested

- **Caution 2 (`@task` API server bug):** Practitioner-reported and issue-filed, but upstream fix status unconfirmed as of June 2026. Verify against current LangGraph API server version before shipping.
- **Caution 7 (`with_structured_output` thinking patch behavior):** The `3b066dc` patch was merged February 2025; subsequent `langchain-anthropic` releases may have changed the exact error path. Always test against your pinned version.
- **Caution 13 (Anthropic model temperature stability):** The arxiv study uses Claude Haiku 4.5 / Sonnet 4.5 on enterprise RAG data. Results may not generalize to other task types or future model versions. Replicate on your own evaluation data before drawing operational conclusions.
- **Caution 16 (position bias):** The IJCNLP-2025 paper focuses on pairwise/list-wise comparison; point-wise single-answer grading (the dominant LangSmith offline evaluator pattern) has not been systematically studied for position effects in the same way.
- **Caution 20 (retrieval thresholding):** Practitioner consensus is consistent but not backed by controlled experimental evidence — largely field experience and community forum reports.

---

## References

1. [interrupt | langgraph - LangChain Reference](https://reference.langchain.com/python/langgraph/types/interrupt)

2. [VII. FAQs & "Gotchas" · LangGraph Cheatsheet](https://sumanmichael.github.io/langgraph-cheatsheet/cheatsheet/faqs-gotchas/) - A comprehensive cheatsheet and practical guide for building applications with LangGraph.

3. [LangGraph Interrupt and Resume Workflow - Part 19/22](https://www.youtube.com/watch?v=gyLaOwsR7U0) - Learn how LangGraph's interrupt mechanism handles workflow pausing and resumption, with a focus on a...

4. [LangGraph · 10/18 · Durable Execution and Idempotency](https://www.youtube.com/watch?v=3wQThYWsB74) - Don't double-bill your customers when a workflow resumes. Learn idempotency and durable execution in...

5. [LangGraph HITL: The @task Caching Gotcha That Cost Me 3 Days](https://dev.to/rigby_/langgraph-hitl-the-task-caching-gotcha-that-cost-me-3-days-1g0j) - ⚡ TL;DR The Problem: LangGraph's @task decorator promises durable execution — caching...

6. [LangGraph HITL Workflow Bug: Silent Error in API ...](https://www.linkedin.com/posts/sambhav-khajanchi-191a84179_langgraph-langchain-ai-activity-7409949119772803072-bhxH) - 🚨 LangGraph developers, this silent bug cost me 3 days. If you're building Human-in-the-Loop (HITL) ...

7. [LangGraph Interrupt and Resume Workflow - Part 15/22](https://www.youtube.com/watch?v=_f1eDVzkuHo) - LangGraph's interrupt mechanism enables dynamic workflow pausing, but conditional interrupt calls ca...

8. [issue with Resuming Interrupted Tool in LangGraph Multi- ...](https://github.com/langchain-ai/langgraph/discussions/4341) - Hi LangGraph team, I'm currently using LangGraph's multi-agent architecture. I'm facing an issue whe...

9. [LangGraph v1 migration guide - Docs by LangChain](https://docs.langchain.com/oss/python/migrate/langgraph-v1)

10. [Define How Deep Your LangGraph Agent Should Think - Medium](https://medium.com/fundamentals-of-artificial-intelligence/define-how-deep-your-langgraph-agent-should-think-0aca2acdaceb) - Handle Maximum Recursion Limit

11. [Reset/Modify Recursion Limit During Runtime · langchain-ai langgraph · Discussion #3232](https://github.com/langchain-ai/langgraph/discussions/3232) - When building graphs that include human-in-the-loop (HITL) nodes, the recursion limit often needs to...

12. [Bug: LiteLLM Integration sets Temperature to 0 for all models, but Claude 3.7 Sonnet requires Temperature=1 when thinking is enabled · Issue #2712 · cline/cline](https://github.com/cline/cline/issues/2712) - What happened? LiteLLM Integration sets temperature to 0: cline/src/api/providers/litellm.ts Lines 6...

13. [[Bug]: Bedrock Sonnet 3.7 with thinking model does not work · Issue #9524 · BerriAI/litellm](https://github.com/BerriAI/litellm/issues/9524) - What happened? Hi team! I'm using LiteLLM as proxy from Cline and I'm trying to work with claude-3-7...

14. [Anthropic Thinking Mode vs Structured Output](https://gist.github.com/donbr/aef4488082a0a25c7b829c3bec7445d2) - Anthropic Thinking Mode vs Structured Output. GitHub Gist: instantly share code, notes, and snippets...

15. [anthropic[patch]: allow structured output when thinking is enabled (#30047) - SemanticDiff](https://app.semanticdiff.com/gh/langchain-ai/langchain/commit/3b066dc00599b7219836b78b39a47dc361fe5d34) - View commit 3b066dc00599b7219836b78b39a47dc361fe5d34 from langchain-ai/langchain using SemanticDiff

16. [How to Achieve Structured Output in Claude 3.7](https://baz.co/resources/how-to-achieve-structured-output-in-claude-3-7-three-practical-approaches) - Achieving reliable structured output in production can be tricky, especially with extended thinking ...

17. [Claude Report — 2026-04-17](https://www.claudenews.com.br/en-US/edicoes/005-2026-04-17) - Claude Opus 4.7 goes GA: 64.3% SWE-Bench Pro, 3.75MP high-res vision, new tokenizer (up to +35% toke...

18. [Opus 4.7 killed budget_tokens: what changed and how to migrate](https://dev.to/ji_ai/opus-47-killed-budgettokens-what-changed-and-how-to-migrate-3ian) - Claude Opus 4.7 dropped April 16 with three silent breaking changes: adaptive-only thinking, empty t...

19. [My Claude Code Broke After Migrating to Opus 4.7—Three Breaking ...](https://note.com/fortune649490/n/n26c4ae33744e?hl=en) - I thought it would just be a matter of "updating to the new model." That was naive.Claude Opus 4.7 w...

20. [Opus 4.8 removes `budget_tokens` and adds fast-throughput mode](https://www.agentic-universe.net/articles/h1XuSjHdQ-fVzVbLs2-3H) - Anthropic shipped Claude Opus 4.8 on May 28, 2026, dropping `budget_tokens` (now returns a 400) and ...

21. [Migration guide - Claude Platform Docs](https://platform.claude.com/docs/en/about-claude/models/migration-guide) - Claude Opus 4.7 has several behavioral differences from Claude Opus 4.6 that are not API breaking ch...

22. [with_structured_output | langchain_cohere](https://reference.langchain.com/python/langchain-cohere/chat_models/ChatCohere/with_structured_output)

23. [withStructuredOutput | @langchain/openai](https://reference.langchain.com/javascript/langchain-openai/ChatOpenAI/withStructuredOutput)

24. [Changelog - Docs by LangChain | B Lab](https://b-lab.team/en/content/dc273ad5-bb39-48e6-baa4-aa576f215f8e) - ️ Recent LangChain updates, including v1.2.0, introduce simplified provider-specific tool parameters...

25. [Versions of langchain libraries do not satisfy - Deep Agents](https://forum.langchain.com/t/versions-of-langchain-libraries-do-not-satisfy/2959) - I cannot import this libs from langchain.agents import AgentExecutor, create_react_agent from langch...

26. [Migrating from langgraph.prebuilt.create_react_agent to ...](https://forum.langchain.com/t/migrating-from-langgraph-prebuilt-create-react-agent-to-langchain-agents-create-agent-missing-feature/1985) - I was using langgraph.prebuilt.create_react_agent which allows me to rewrite the message history as ...

27. [Upgrading langgraph-checkpoint from 2.0.26 to 2.1.0 breaks our code · Issue #5385 · langchain-ai/langgraph](https://github.com/langchain-ai/langgraph/issues/5385) - When upgrading the langgrapg-checkpoint package from 2.0.26 to 2.1.0 it breaks our code. ValueError:...

28. [Breaking change on minor version of langgraph-checkpoint-postgres after 2.0.21 · Issue #5862 · langchain-ai/langgraph](https://github.com/langchain-ai/langgraph/issues/5862) - Checked other resources This is a bug, not a usage question. For questions, please use the LangChain...

29. [LangGraph Over Time - GitHub Pages](https://langchain-ai.github.io/langgraphjs/versions/) - Build language agents as graphs

30. [Building AI Agents with LangGraph: From Prototype to Production](https://www.abhishekchauhan.it/blog/building-ai-agents-langgraph-production) - Production-ready AI agents with LangGraph — durable execution, multi-agent orchestration, interrupt-...

31. [A Multi Model Study on the Inconsistency of LLM Judge](https://arxiv.org/abs/2603.04417) - Large language models are increasingly used as automated evaluators in research and enterprise setti...

32. [How to define an LLM-as-a-judge evaluator - Docs by LangChain](https://docs.langchain.com/langsmith/llm-as-judge) - This guide shows you how to define an LLM-as-a-judge evaluator for offline evaluation using the Lang...

33. [How to improve your evaluator with few-shot examples](https://docs.langchain.com/langsmith/create-few-shot-evaluators) - This guide covers how to set up few-shot examples as part of your LLM-as-a-judge evaluator and apply...

34. [Why did my evaluator token usage and costs increase after ...](https://support.langchain.com/articles/7643067789-why-did-my-evaluator-token-usage-and-costs-increase-after-upgrading-langsmith?threadId=6bff1470-8a6f-4b01-a88b-59a638f677ac) - LangChain Support Portal

35. [[PDF] A Systematic Study of Position Bias in LLM-as-a-Judge](https://aclanthology.org/2025.ijcnlp-long.18.pdf) - This exploratory study evaluates position bias in LLM judges across pairwise and list-wise compariso...

36. [Evaluator Templates: Portable Primitives for Agent Eval Suites](https://agentpatterns.ai/verification/evaluator-templates/) - Treat LLM-as-judge evaluators as reusable, parameterised templates — but only for the subset of eval...

37. [LLM as Judge in LangSmith: Automated Evaluation That Actuall...](https://www.lubulabs.com/ai-blog/langsmith-llm-as-judge) - Research across 250,000+ annotated evaluation cases shows LLM judges achieve approximately 85% align...

38. [FAISS score filtering is done twice with and without applied relevance_fn · Issue #21419 · langchain-ai/langchain](https://github.com/langchain-ai/langchain/issues/21419) - Checked other resources I added a very descriptive title to this issue. I searched the LangChain doc...

39. [Wrong implementation of score_threshold in Faiss vectorstore #6526](https://github.com/langchain-ai/langchain/issues/6526) - In the similarity_search, the score returned from index is either L2 or inner production, basically ...

40. [problems of choosing score_threshold in similarity_search_with_relevance_scores and faiss storage with distance== DistanceStrategy.MAX_INNER_PRODUCT · Issue #32045 · langchain-ai/langchain](https://github.com/langchain-ai/langchain/issues/32045) - Checked other resources I added a very descriptive title to this issue. I used the GitHub search to ...

41. [Setting similarity score threshold for FAISS retriever in LangChain](https://community.latenode.com/t/setting-similarity-score-threshold-for-faiss-retriever-in-langchain/37940) - I'm working with LangChain and FAISS vector store but I'm having trouble configuring the similarity ...

42. [RetryPolicy | langgraph](https://reference.langchain.com/python/langgraph/types/RetryPolicy)

43. [feat: Add state-modifying retry policies by NikitaZelenskis · Pull Request #2957 · langchain-ai/langgraph](https://github.com/langchain-ai/langgraph/pull/2957) - Add state-modifying retry policies Description This PR adds support for state-modifying retry polici...

44. [RetryPolicy | @langchain/langgraph](https://reference.langchain.com/javascript/langchain-langgraph/web/RetryPolicy) - JavaScript/TypeScript API reference for web.RetryPolicy in @langchain/langgraph. Part of the LangCha...

45. [How to handle model rate limits - Docs by LangChain](https://langchain-5e9cc07a.mintlify.app/langsmith/rate-limiting)

46. [evaluation](https://docs.langchain.com/langsmith/evaluation)

47. [Checkpointers - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/checkpointers)

