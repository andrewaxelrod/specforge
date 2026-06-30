# SpecForge — Build Spec

> Implements `01-overview.spec.md` (architecture & intent, final — do not redesign). Pinned values cite the research notes under `specs/research/` as `[src: … note]`. Code blocks are skeletons/signatures only, never full bodies.

---

## 1 · Intent & invariants

SpecForge turns a one-line business requirement into a grounded, human-approved spec. Two information channels at different trust levels: **research is drafting input; company standards are the only grounding authority.** Rule: *ground, don't recall*.

- **I1 — Firewall.** `research_context` NEVER reaches the judge; the judge reads `draft` + `context_docs` only. True in node code (judge never references `research_context`) AND visible in the trace (judge span inputs contain `context_docs`, not `research_context`; a sentinel metadata key asserts exclusion). [§4 judge, §8]
- **I2 — Bounded loop, Python owns policy.** The revise↔judge loop is bounded by `MAX_REVISIONS = 2`. The judge reports facts only; a pure-Python `route_after_judge` owns pass/fail. Termination via an explicit `revision_count` counter + conditional edge — NEVER `recursion_limit`. [§2]
- **I3 — Retrieve before research.** `retrieve` runs before `generate_research_query`; the research query is gap-driven (scoped against `context_docs`). [§2]
- **I4 — Revise is research-blind.** `revise` reads `draft` + `ungrounded` + `coverage_gaps` + `context_docs`, NEVER `research_context`. [§4 revise]
- **I5 — HITL is side-effect-free before interrupt.** `human_approval` does NO writes/external calls before `interrupt()` — read-and-interrupt only (the node re-executes from its top on resume). [§7]
- **I6 — No tools, no model-driven tool-calling.** No `@tool` / `StructuredTool` / `bind_tools` / `ToolNode` / `tools_condition` / `create_react_agent` anywhere. `deep_research` = plain async node calling Perplexity directly; `finalize` = plain `write_text`. Control flow lives entirely in graph edges + the router. [src: Tool note] [§5, §8]
- **I7 — All models live, never stubbed, never fabricated.** Every model call in the product CLI is live — Anthropic (`generate_research_query`/`draft`/`judge`/`revise`), Perplexity (`deep_research`), Voyage (`retrieve` query embedding; the prebuilt index is cached vectors of live embeddings, not a stub). There is **no fixture/degraded fallback**: a terminal `deep_research` failure HALTS the run (fail loud, §5), the system never substitutes canned research. The judge ABSTAIN short-circuit (§4) skips an LLM call but returns a *principled* verdict, not fabricated output. [§4, §5, §7]

---

## 2 · Graph topology & state

### Topology

Sequential graph with one bounded back-edge. No fan-out → no super-step has two writers of the same field → no field needs a reducer (last-write-wins). [src: Persistence note]

```
START → retrieve → generate_research_query → deep_research → draft → judge
judge → route_after_judge (conditional):
    clean OR revision_count >= MAX_REVISIONS → human_approval
    else                                     → revise
revise → judge            (back-edge; revise increments revision_count)
human_approval → route_after_approval (conditional):
    approved → finalize → END
    rejected → END        (no file write — reject must not land a spec on disk)
```

Wiring sketch:

```python
builder = StateGraph(AgentState)
builder.add_node("retrieve", retrieve)
builder.add_node("generate_research_query", generate_research_query)
builder.add_node("deep_research", deep_research,             # async, see §5
                 retry_policy=PPLX_RETRY, timeout=PPLX_TIMEOUT)
                 # NO error_handler — on exhausted retries the node raises and the
                 # run HALTS (no fixture fallback; never fabricate research). I7/§5
builder.add_node("draft", draft)
builder.add_node("judge", judge)
builder.add_node("revise", revise)
builder.add_node("human_approval", human_approval)
builder.add_node("finalize", finalize)

builder.add_edge(START, "retrieve")
builder.add_edge("retrieve", "generate_research_query")
builder.add_edge("generate_research_query", "deep_research")
builder.add_edge("deep_research", "draft")
builder.add_edge("draft", "judge")
builder.add_conditional_edges("judge", route_after_judge,
                              {"revise": "revise", "human_approval": "human_approval"})
builder.add_edge("revise", "judge")
builder.add_conditional_edges("human_approval", route_after_approval,
                              {"finalize": "finalize", "end": END})
builder.add_edge("finalize", END)

graph = builder.compile(checkpointer=checkpointer)           # §3
```

> Because `deep_research` is `async def`, the **whole graph must be driven with `ainvoke`/`astream`** (an async node on a sync run path serializes/blocks). [src: Tool note] [§7 CLI]

`route_after_judge` is pure Python (no LLM), returns a string key:

```python
def route_after_judge(state: AgentState) -> Literal["revise", "human_approval"]:
    clean = not state["ungrounded"] and not state["coverage_gaps"]
    if clean or state["revision_count"] >= MAX_REVISIONS:   # MAX_REVISIONS = 2
        return "human_approval"
    return "revise"
```

`route_after_approval` is the second pure-Python router — it gates the file write so a reject never reaches `finalize`:

```python
def route_after_approval(state: AgentState) -> Literal["finalize", "end"]:
    return "finalize" if state.get("approved") else "end"   # rejected/unapproved → END, no spec on disk
```

### State — flat TypedDict, all primitives

`TypedDict` (not Pydantic): no per-update validation overhead, the canonical state type. [src: Persistence note]

```python
from typing import Literal, Optional
from typing_extensions import TypedDict

class AgentState(TypedDict, total=False):
    # ── inputs / pipeline ──────────────────────────────────────────────
    requirement: str            # the one-line ask (input)
    research_query: str         # gap-driven query  (genq writes)
    research_context: str       # Perplexity brief  (deep_research writes) — NEVER seen by judge (I1)
    context_docs: list[str]     # retrieved standards (retrieve writes) — grounding authority
    draft: str                  # current spec        (draft/revise write)
    # ── grounding signal (retrieve writes; judge reads to ABSTAIN) — §6 ─
    grounding_matched: bool     # False ⇒ no standard above threshold ⇒ judge ABSTAINs (not "flood ungrounded")
    grounding_signal: Literal["standards_matched", "no_standards_matched"]
    best_score: Optional[float] # top candidate relevance (for LangSmith threshold calibration)
    # ── judge outputs ─────────────────────────────────────────────────
    ungrounded: list[str]       # convention claims with no backing standard
    coverage_gaps: list[str]    # applicable standards the draft missed
    grounded_map: dict[str, str]# claim → standard id that grounds it
    judge_notes: str            # human-readable judge summary
    # ── control / HITL ────────────────────────────────────────────────
    revision_count: int         # bounded loop counter (draft resets to 0; revise +=1)
    approved: bool              # human verdict
    final_output: str           # path written (finalize writes)
    # ── deep_research idempotency (retry safety) — §5 ──────────────────
    # NO degraded/research_source fields: deep_research has no fixture fallback;
    # a terminal failure halts the run (fail loud, I7/§5).
    _perplexity_request_id: Optional[str]  # internal idempotency key (see §5 caveat)
```

**No reducers** — the graph is sequential, last-write-wins; add reducers only if fan-out is ever introduced (`operator.add` for list-accumulate, `add_messages` for messages — two parallel writers of a no-reducer field raise `InvalidUpdateError`). [src: Persistence note]

**Field-name collision note for eval:** the judge's predicted output and the eval gold labels both want a `flags` concept. To avoid the `gold_flags` collision in evaluators, the eval-adapter emits `predicted_flags`, derived **positionally** from the judge's ungrounded set against `claim_candidate_ids`. The adapter and eval-mode judge contract live in §9; `AgentState`/`JudgeVerdict` do **not** carry the eval field names (`draft_spec`/`predicted_flags`/`ungrounded_ids`) — the adapter maps between them. [src: Eval note]

---

## 3 · Persistence & durability

A checkpointer is **required** (it powers both `interrupt()` resume and crash-durability of the multi-minute research call). [overview §Persistence]

| Profile | Checkpointer | Import | Package |
|---|---|---|---|
| Dev / unit tests | `InMemorySaver` | `from langgraph.checkpoint.memory import InMemorySaver` | bundled in `langgraph` |
| **Durable single-process (ship this)** | `SqliteSaver` | `from langgraph.checkpoint.sqlite import SqliteSaver` | `langgraph-checkpoint-sqlite` (separate) |
| Multi-replica (future) | `PostgresSaver` | `from langgraph.checkpoint.postgres import PostgresSaver` | `langgraph-checkpoint-postgres` (separate) |

[src: Persistence note, Cautions note]

- `MemorySaver` is an older alias resolving to the same in-memory impl — **standardize on `InMemorySaver`** for new code. [src: Persistence note]
- Attach once at compile: `builder.compile(checkpointer=checkpointer)`. Every `ainvoke`/`astream` then reads/writes through it. [src: Persistence note]
- `thread_id` lives under `config["configurable"]["thread_id"]` and **must be `str(uuid.uuid4())`** (a `thread_id` >255 chars overflows the DB column). [src: Persistence note]
- **Postgres (future):** `.setup()` once (migration step, not every boot); manual `psycopg.Connection` needs `autocommit=True` + `row_factory=dict_row` or it raises `TypeError`; the LangSmith Agent Server manages its own checkpointer via `POSTGRES_URI`. [src: Persistence note]

### StateSnapshot semantics

The checkpointer persists a `StateSnapshot` at every super-step boundary: all reducer-merged channel values, `next` (nodes to run next), the step counter, and pending writes from nodes that finished before a mid-super-step failure. On the next `ainvoke` with the same `thread_id`, completed nodes are skipped; only the interrupted super-step re-executes. [src: Persistence note]

### Durability mode

Per-run kwarg, independent of backend. **Use `durability="sync"`** for SpecForge (HITL + long research call): every super-step is durable before the next starts (+1 DB write/step, worth it). NEVER `"exit"` (no crash recovery between super-steps). `"async"` is an acceptable perf-leaning alternative (tiny crash window). [src: Persistence note, Cautions note]

```python
async for chunk in graph.astream(input, config=config, durability="sync"):
    ...
```

(warning) **Checkpoint DB is version-coupled.** Pin `langgraph` and `langgraph-checkpoint-*` separately; minor bumps have broken *existing* serialized state (e.g. checkpoint `2.0.26→2.1.0` #5385; postgres `2.0.22+` metadata #5862). Test upgrades against a snapshot of existing threads, not just clean start. [src: Cautions note] [§11]

---

## 4 · Node configuration

| # | Node | Model | Temp | Thinking | max_tokens | Structured |
|---|------|-------|------|----------|------------|------------|
| 1 | `retrieve` | embeddings (see §6) | — | — | — | — |
| 2 | `generate_research_query` | `claude-opus-4-8` | 1 (forced, do not set) | **adaptive** + `effort:"high"` | 2048 | no |
| 3 | `deep_research` | Perplexity `sonar-deep-research` | 0.2 | `reasoning_effort:"high"` | ~5000 | no |
| 4 | `draft` | `claude-sonnet-4-6` | 0.6 | off | 6000 | no |
| 5 | `judge` | `claude-opus-4-8` | **0** | off | 3000 | **yes** (`json_schema`) |
| — | `route_after_judge` | pure Python | — | — | — | — |
| 6 | `revise` | `claude-sonnet-4-6` | 0.3 | off | 6000 | no |
| 7 | `human_approval` | `interrupt()` | — | — | — | — |
| 8 | `finalize` | `write_text` | — | — | — | — |

Temps / max_tokens / model IDs are settled design values from the overview model-config table (01-overview §Model configuration); only version-pinned API surfaces carry `[src: research note]` citations.

### Extended thinking — CORRECTION to the overview (load-bearing)

The overview says node 2 uses a thinking **token budget** on `claude-opus-4-8`. **That is wrong for Opus 4.8.** Opus 4.7 (2026-04-16) and 4.8 (2026-05-28) **removed `budget_tokens`** — passing it returns a hard 400. [src: Cautions note pitfall-red]

**Node 2 (`generate_research_query`) — correct config:**
```python
ChatAnthropic(
    model="claude-opus-4-8",
    max_tokens=2048,
    thinking={"type": "adaptive"},          # NOT {"type":"enabled","budget_tokens":N}
    output_config={"effort": "high"},        # depth knob replacing budget_tokens
    # NO temperature / top_p / top_k — any non-default value → 400 with thinking on
    # add "display":"summarized" inside thinking only if surfacing reasoning in CLI
)
```
- **Thinking forces `temperature = 1`** and is incompatible with `temperature`/`top_k` — so simply **omit `temperature` from the constructor entirely** on any thinking-enabled instance (do not pass `1`; pass nothing). [src: Cautions note, Eval note]
- `thinking={"type":"adaptive"}` + `output_config={"effort":...}` is the post-4.7 surface. Pre-upgrade `grep -r "budget_tokens"` and `grep -r "temperature"`. (Exact `langchain-anthropic` kwarg names: §13 OPEN.) [src: Cautions note]

### Judge structured output (I1 firewall lives here)

```python
JUDGE_LLM = ChatAnthropic(model="claude-opus-4-8", temperature=0, max_tokens=3000)
structured = JUDGE_LLM.with_structured_output(JudgeVerdict, method="json_schema")
verdict: JudgeVerdict = structured.invoke(judge_messages)   # judge_messages built from draft + context_docs ONLY
```
- **`method="json_schema"`** = native Anthropic structured output. Valid method strings are `"function_calling"` (default) and `"json_schema"`; **`"json_mode"`/`"json_object"` are NOT valid** in current `langchain-anthropic`. [src: Eval note]
- **Thinking MUST be OFF on the judge.** `with_structured_output` routes through forced tool calling for `langchain-anthropic` regardless of the method string, and forced tool use is prohibited under thinking → runtime `OutputParserException`. Temp 0 + thinking off also makes the eval reproducible. [src: Cautions note, Eval note]
- Method-string behavior varies by provider/version, and LangChain v1.1.0 `ProviderStrategy` can override the explicit `method` under `create_agent` middleware (not used here). Specify `method` explicitly; that the call resolves to native structured output is §13 OPEN. [src: Cautions note]

`JudgeVerdict` schema (Pydantic model used only as the structured-output target, not as graph state):

```python
class JudgeVerdict(BaseModel):
    ungrounded: list[str]          # convention claims lacking a backing standard
    coverage_gaps: list[str]       # applicable standards the draft missed
    grounded_map: dict[str, str]   # claim → grounding standard id
    notes: str                     # summary; judge reports facts only, NO routing field
```
The judge node maps `verdict` → state fields and returns; it makes **no routing decision** (I2). Judge prompt carves out user-driven *what* requirements ("upload CSV") so only convention-level *how* claims are graded. [overview §judge]

**Grade against the standard's *value*, not just its topic.** A claim is `ungrounded` when no retrieved standard backs **the specific assertion** — this includes a claim that *contradicts* a retrieved standard (e.g. draft "rate limit 100 req/min" vs `ACME-SEC-004`'s ratified 240 req/min: the standard is retrieved and on-topic, but it does not back "100", so → `ungrounded`). The prompt must NOT treat "a same-topic standard was retrieved" as grounding. This is what gate (d) and several `_DEMO-CLAIMS.md` rows (pagination, timestamps) exercise.

**ABSTAIN short-circuit (§6 no-match).** If `state["grounding_matched"] is False` (retrieve found no standard above threshold), the judge returns the ABSTAIN verdict directly — `{"ungrounded": [], "coverage_gaps": [], "grounded_map": {}, "judge_notes": "ABSTAIN: no_standards_matched"}` — and makes **no LLM call**. With empty `context_docs` there is nothing to ground against, so grading would only manufacture false `ungrounded` flags (the "flood" the overview warns of). `route_after_judge` then treats it as clean → human, who reads the abstention in `judge_notes` / the interrupt payload (§7). The short-circuit still reads `draft` + `context_docs` only (I1).

### `draft` / `revise`
Plain `ChatAnthropic` calls, `claude-sonnet-4-6`, thinking off. `draft` reads `requirement` + `research_context` + `context_docs`, resets `revision_count=0`. `revise` reads `draft` + `ungrounded` + `coverage_gaps` + `context_docs` (I4 — NOT `research_context`), increments `revision_count`. Temp 0.6 vs 0.3 respectively. [overview §draft, §revise]

(warning) **One retry layer per call type.** If a node ever gets a `RetryPolicy` AND its LLM uses `.with_retry()`, one failing call double-retries. Use `.with_retry()` on the model for in-node LLM transient errors; reserve node `RetryPolicy` for infra. Document which owns which. [src: Cautions note]

### `finalize` — plain `write_text`, no tool

`def finalize(state) -> dict`: write `state["draft"]` to `outputs/spec.md` (`mkdir(parents=True, exist_ok=True)`, `encoding="utf-8"`); return `{"final_output": str(path)}`. No `@tool`, no LLM. **Reached only on approval** — `route_after_approval` (§2) sends rejected/unapproved runs straight to `END`, so `finalize` never writes an unapproved draft. There is no `ToolNode.handle_tool_errors` safety net — surface `PermissionError`/`OSError` via normal Python. [src: Tool note] (warning) If `finalize` ever gets a `RetryPolicy`, use temp-path-then-atomic-rename to avoid duplicate/partial writes on retry. [src: Cautions note]

---

## 5 · `deep_research` node (plain node + direct Perplexity call)

**Plain `async def` node.** Reads `research_query`, writes `research_context`. NO `@tool`, NO `args_schema`, NO `response_format`, NO `ToolException` — those exist only to feed `ToolNode`, which SpecForge does not use. The node owns its own error handling and what lands in state. [src: Tool note] (I6)

### Confirmed Sonar request schema

Pick the **async submit-and-poll** mode (decouples HTTP connection lifetime from a 2–5 min job; dodges mid-run connection drops). [src: Resilience note]

- **Submit:** `POST https://api.perplexity.ai/v1/async/sonar` → returns `request_id` immediately (~5 RPM limit).
- **Poll:** `GET https://api.perplexity.ai/v1/async/sonar/{request_id}` until `status == "COMPLETED"` (~6000 RPM). Terminal failures: `"FAILED"`, `"CANCELLED"` (raise). [src: Resilience note]
- Auth header: `{"Authorization": f"Bearer {os.environ['PERPLEXITY_API_KEY']}", "Content-Type": "application/json"}`.

Request body (shared by submit; the sync `/v1/sonar` body is identical):
```python
payload = {
    "model": "sonar-deep-research",                       # confirmed
    "messages": [{"role": "user", "content": research_query}],
    "reasoning_effort": "high",   # {minimal,low,medium,high}; "low" for cheap test; OMIT/null for default — "default" is NOT valid
    "search_recency_filter": "month",  # {hour,day,week,month,year}
    "search_mode": "academic",    # {web(default),academic,sec}
}
# add reasoning_effort / search_recency_filter only when not None
```
**`search_mode`:** default `"academic"` for regulatory/research-heavy requirements (the take-home's target); `"web"` otherwise, `"sec"` for filings. Set explicitly — the API default is `"web"`. [src: Tool note §5]

Polling constants: `POLL_INTERVAL_S=10`, `MAX_POLL_ATTEMPTS=30` (=5 min cap). Per-poll httpx client `timeout=15.0`; submit client `timeout=30.0`. If you instead use the **sync** `/v1/sonar` endpoint, set `httpx.AsyncClient(timeout=600.0)` — the ~5 s default silently kills the multi-minute call. [src: Resilience note, Tool note]

### Response / citation shape + provenance

```python
data = resp.json()
answer = data["choices"][0]["message"]["content"]   # NOTE the [0] — choices is an ARRAY
citations = data.get("citations") or []             # array[str] of plain URLs; citations[i] ↔ inline [i+1]
search_results = data.get("search_results") or []   # array of {title,url,date,last_updated,snippet}
# usage = {prompt_tokens, completion_tokens, reasoning_tokens, num_search_queries, cost{...}}
url_to_meta = {r["url"]: r for r in search_results} # merge by URL for full provenance
```
(warning RED) The Tool note's own example code writes `data["choices"]["message"]["content"]` (missing `[0]`, line 428) — **that is a bug**; `choices` is an array, the `[0]` index is required or it raises `TypeError`/`KeyError`. [src: Tool note §5]

**Provenance, not authority.** Keep citations in `research_context` (or a provenance side-field) for human spot-check only. They NEVER feed the judge (I1). [src: Tool note §5]

### Resilience wiring (RetryPolicy / TimeoutPolicy)

Imports: `from langgraph.types import RetryPolicy, TimeoutPolicy, default_retry_on`. (Not `langgraph.pregel` — still re-exports but non-canonical.) Requires `langgraph>=1.2` for `TimeoutPolicy`/`set_node_defaults`. (No `Command`/`NodeError` here — those were for the removed `error_handler`.) [src: Resilience note]

```python
PPLX_TIMEOUT = TimeoutPolicy(run_timeout=300.0, idle_timeout=60.0, refresh_on="auto")
# 5-min hard cap (Deep Research averages 60-120s); abort if no progress for 60s.

PPLX_RETRY = RetryPolicy(initial_interval=5.0, backoff_factor=2.0, max_interval=60.0,
                         max_attempts=2, jitter=True, retry_on=_pplx_retry_on)
# max_attempts=2 = 1 try + 1 retry. Defaults (max_attempts=3 + backoff) would compound to ~400s on a stuck job.

def _pplx_retry_on(exc: BaseException) -> bool:
    # perplexityai SDK exception types
    if isinstance(exc, (pplx.RateLimitError, pplx.APIConnectionError)):
        return True
    if isinstance(exc, pplx.APIStatusError):
        return exc.status_code >= 500          # 5xx retry, 4xx no
    if isinstance(exc, (pplx.AuthenticationError, pplx.ValidationError)):
        return False
    return default_retry_on(exc)               # MUST fall through or you REPLACE the default exclusions
```
[src: Resilience note]

**Node body shape** — `async def deep_research(state, runtime) -> dict`. Read `runtime.execution_info.node_attempt` (1-indexed); if `attempt > 1` and `_perplexity_request_id` present, poll that in-flight job first (return on COMPLETED) before re-submitting. Otherwise submit, then poll up to `MAX_POLL_ATTEMPTS`, calling `runtime.heartbeat()` each poll. On COMPLETED return `{"research_context": …}`; on FAILED/CANCELLED raise; on exhaustion raise `TimeoutError`. There is **no `error_handler`** — a terminal failure propagates out of the graph and HALTS the run (see *Failure handling* below); the node never substitutes canned research. Rules:
- **Do NOT wrap the node body in `asyncio.timeout()`** — redundant with `TimeoutPolicy`, interferes with LangGraph cancellation. `asyncio.timeout()` is fine inside helpers to cap individual round-trips. [src: Resilience note pitfall-orange]
- **Do NOT `try/except`-swallow** transient exceptions — that defeats `RetryPolicy`. Only catch expected *non-retryable inline* conditions (e.g. a valid-but-empty result). [src: Resilience note]
- (warning RED idempotency gap) Timeout clears partial writes → `_perplexity_request_id` written mid-node is lost → retry double-submits a billable job. Fix = commit the id from an upstream node / `runtime.store` before the long poll; acceptable at take-home scale. [src: Resilience note]

### Failure handling — fail loud, no fallback (I7)

**No `error_handler`, no fixture, no degraded mode.** Per product decision (I7 — no model is ever stubbed; the system never fabricates research), `deep_research` has no fallback path. The live Perplexity call is always attempted and retried first (`PPLX_RETRY` = 1 try + 1 retry); once retries are exhausted (or on a terminal `FAILED`/`CANCELLED`), the node raises. With **no `error_handler` attached**, the exception propagates out of the graph and the run HALTS — no draft is produced, no `outputs/spec.md` is written.

- The CLI (§7) catches the propagated exception at the run boundary, surfaces a clear `research failed — run aborted` message to the human, and exits non-zero. (This is an exception, **not** a `GraphInterrupt` — keep the two paths distinct; never bare-except inside a node, §7.)
- Because the checkpointer persists state at each super-step (§3, `durability="sync"`), the human can re-invoke with the **same `thread_id`** to retry `deep_research` from its checkpoint once the upstream/API issue clears — a retry of the live call, not a stub.
- `interrupt()` bypasses retry (GraphBubbleUp) — irrelevant here since `deep_research` does not interrupt. [src: Resilience note]

(warning) The recency/mode params are documented on the sync `/v1/sonar` reference; confirm they're accepted on `/v1/async/sonar`. Full live-schema confirmation is §13 OPEN. [src: Tool note §5]

---

## 6 · Retrieval layer

`retrieve` is the only non-generative call: FAISS similarity search over `company_docs/` (subdirs: `api-design/`, `engineering/`, `house-standards/`, `security/`). Embeddings only, no LLM. [overview §retrieve]

(warning RED) **Index only the standards subdirs — exclude the top-level `_`-prefixed meta files.** `company_docs/_DEMO-CLAIMS.md` is the **eval answer key** (draft claim → expected verdict → governing standard) and `company_docs/_SOURCES.md` is attribution. If either is embedded, a query retrieves the answer key into `context_docs` and silently corrupts both production grounding and the eval. `build_index` MUST restrict the corpus to the four subdirs (or glob `company_docs/**/*.md` then drop any path whose filename starts with `_`). [§10]

**Embedding model: ship `voyage-3.5`** (Anthropic-recommended; the overview's lead choice). Set `VOYAGE_API_KEY`; pin in `index_manifest.json.embedding_model`. **The chosen model must be pinned exactly** (name + version) — index identity = embedding model + dim + normalization, and drift fails *silently* at query time. [src: FAISS note] (The FAISS note's worked config uses `BAAI/bge-large-en-v1.5` via HuggingFace; the pinning discipline transfers.) Confirm the embedder's normalization story (§13 OPEN).

### The two pitfalls that break thresholds

1. **L2-vs-cosine sign inversion.** LangChain FAISS defaults to `IndexFlatL2`; `DistanceStrategy.COSINE` silently does nothing (falls back to `IndexFlatL2`). `similarity_search_with_score` returns **raw FAISS distances** (L2: lower = more similar). A threshold means opposite things on L2 vs IP. **Fix: normalize embeddings to unit L2 norm so L2 distance is cosine-equivalent and bounded `[0,2]`.** [src: FAISS note pitfall-red]
   ```python
   # build-time:
   FAISS.from_documents(docs, embeddings,
                        distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE,
                        normalize_L2=True)
   # if HuggingFace: encode_kwargs={"normalize_embeddings": True}
   # do NOT combine normalize_L2=True with MAX_INNER_PRODUCT (UserWarning)
   ```
2. **`similarity_score_threshold` double-filter bug (GitHub #21419).** The `search_type="similarity_score_threshold"` retriever filters twice (raw distance, then again after the relevance transform) → inconsistent. **Do NOT use that retriever.** Call `similarity_search_with_relevance_scores` directly and filter manually. [src: FAISS note pitfall-red]

### The "no standards matched" signal (supersedes the overview's `k=4`)

The overview's fixed `k=4` is superseded by threshold-based retrieval: fetch `MAX_CANDIDATES=10` then filter by `RELEVANCE_THRESHOLD=0.75` — the final result count is variable, not a forced top-k. This realizes the overview's "planned refinement" (a score threshold so a genuine no-match returns empty instead of weak matches). [src: FAISS note]

```python
RELEVANCE_THRESHOLD = 0.75      # cosine-equivalent similarity
MAX_CANDIDATES      = 10        # fetch window (NOT a forced top-k)
MIN_RESULTS         = 1

candidates = vs.similarity_search_with_relevance_scores(query, k=MAX_CANDIDATES)  # [(doc, score)], desc
above = [(d, s) for d, s in candidates if s >= RELEVANCE_THRESHOLD]
```
- Inject a relevance fn matched to normalized-L2 vectors by setting `vs.override_relevance_score_fn` **after `load_local`** to `cosine = max(0.0, 1.0 - raw_l2**2 / 2.0)` (normalized-L2 distance → cosine sim in [0,1]). [src: FAISS note]
- If `len(above) < MIN_RESULTS` → emit `GroundingResult(matched=False, signal="no_standards_matched")`. **`matched=False` is a first-class output, not an error**; the judge then **ABSTAINs** (`"ABSTAIN: no_standards_matched"`) rather than grounding against weak matches. This is what lets the judge tell "nothing governs this" from "weak match." Log `best_score` for LangSmith calibration. [src: FAISS note] **State plumbing:** `retrieve` maps the `GroundingResult` onto state — `context_docs` (matched docs, possibly empty), `grounding_matched` (bool), `grounding_signal`, and `best_score` (§2). The judge reads `grounding_matched`; when `False` it ABSTAINs **in-node, without an LLM call** (§4), so `route_after_judge` hands the human a flagged-but-not-flooded draft instead of grading against zero standards.
   ```python
   @dataclass
   class GroundingResult:
       query: str
       matched: bool
       documents: list[tuple[Document, float]] = field(default_factory=list)
       best_score: Optional[float] = None
       signal: str = "no_standards_matched"   # or "standards_matched"
   ```
- (warning) `load_local` does NOT accept `relevance_score_fn`; setting `vs.override_relevance_score_fn` directly is community practice — verify the kwarg surface against the installed `langchain-community` (§13 OPEN). Also confirm whether `similarity_search_with_score` returns **squared** or non-squared L2 on that version: the `raw_l2**2/2` formula assumes NON-squared distance in [0,2]; if the API returns squared L2, the `**2` is wrong. [src: FAISS note pitfall-yellow]

### Index build, versioning, embedding pin

- **Prebuilt-and-committed (or artifact-stored) frozen index** — never build at eval-run time, for bit-identical eval runs. Rebuild only when source-corpus SHA-256 changes. [src: FAISS note] The `source_corpus_sha256` (and the document loader) cover **only** the four standards subdirs — the excluded `_`-prefixed meta files must not affect the corpus hash or land in the index (see corpus-scope warning above).
- `save_local` writes `<name>.faiss` + `<name>.pkl`. `load_local(..., allow_dangerous_deserialization=True, distance_strategy=EUCLIDEAN_DISTANCE, normalize_L2=True)` — the flag is **required** (pickle executes arbitrary code); only on trusted self-built indexes. [src: FAISS note]
- **Sidecar `index_manifest.json`** co-versions the index: `embedding_model`, `normalize_embeddings`, `distance_strategy`, `normalize_L2`, `source_corpus_sha256`, `num_documents`, `langchain_community_version`, `faiss_cpu_version`, `index_version`, `build_timestamp`. Validate at load (assert `embedding_model` + `normalize_embeddings` match expected, fail fast). [src: FAISS note]
- For hash-driven rebuilds use the LangChain indexing API with **`cleanup="full"`** (NOT `"incremental"` — incremental does not delete docs whose source was removed, leaving withdrawn standards retrievable, dangerous for a sole-authority corpus). `from langchain_core.indexing import index` + `SQLRecordManager`; set `force_update=True` when the embedding model changes. Don't mix the indexing API with a manually built index. [src: FAISS note]

---

## 7 · Human-in-the-loop

`human_approval` surfaces the best available draft + grounding findings, blocks, and resumes with the human verdict. [overview §human_approval]

```python
from langgraph.types import interrupt   # raises GraphInterrupt; runtime saves state + surfaces payload

def human_approval(state: AgentState) -> dict:
    # I5: NO writes / external calls before interrupt() — node re-executes from TOP on resume
    decision = interrupt({
        "draft": state["draft"],
        "ungrounded": state["ungrounded"],
        "coverage_gaps": state["coverage_gaps"],
        "judge_notes": state["judge_notes"],
        "grounding_signal": state.get("grounding_signal", "standards_matched"),  # surface ABSTAIN to the human
    })
    # everything below runs only AFTER the human responds:
    if decision is False:
        return {"approved": False}
    if isinstance(decision, dict):                 # inline edit
        return {"approved": True, "draft": decision["draft"]}
    return {"approved": True}
```

- **Reject routes to `END`, not `finalize`.** `route_after_approval` (§2) gates the file write on `state["approved"]`; a rejected (or never-approved) run terminates without writing `outputs/spec.md`. `approved` is a *read* field, not just a recorded verdict — `finalize` only ever sees an approved or inline-edited draft.
- **Re-execution-on-resume:** LangGraph resumes from the **top of the node**, not the line after `interrupt()`. This node is safe because it only reads state then interrupts. Keep it that way. [src: Persistence note, Cautions note] (I5)
- **NEVER wrap `interrupt()` in `try/except Exception`** — it works by raising `GraphInterrupt`; a bare except silently eats it. [src: Persistence note pitfall-red]
- **Do NOT make `interrupt()` calls conditional or reorder them** across deploys while threads are mid-flight — resume values match interrupts **by positional index**; a mismatch silently misroutes. This node has exactly one `interrupt()`; keep it structurally static. [src: Persistence note, Cautions note]
- Resume input is **`Command(resume=...)` ONLY** — never `Command(update=...)` to continue. Plain dict starts a new turn. [src: Persistence note]

### CLI approve / reject / edit loop

`thread_id` is **constant across loop iterations** so the runtime always loads the right checkpoint. First iteration = plain dict input; thereafter `Command(resume=resume_val)`. The loop handles any number of sequential interrupts without knowing the count. [src: Persistence note]

```python
config = {"configurable": {"thread_id": str(uuid.uuid4())}}
stream_input = {"requirement": requirement}            # first run: plain dict
while True:
    interrupted = False
    async for ev in graph.astream_events(stream_input, config=config, version="v3",
                                         durability="sync"):
        ...  # render; capture stream.interrupts (v3) / each intr.value
    # if an interrupt surfaced:
    raw = input("approve / reject / edit <json>: ")
    if raw == "reject":      resume_val = False
    elif raw == "approve":   resume_val = True
    else:                    resume_val = json.loads(raw.removeprefix("edit "))
    stream_input = Command(resume=resume_val)
    # break when the stream completes with no interrupt
```
- Interrupt payload surfaces as `stream.interrupts` under `astream_events(..., version="v3")` (also `stream.interrupted` bool, `.output`, `.messages`; each interrupt `.value`); as `result["__interrupt__"]` under `.invoke()`. Use **v3 streaming** throughout (and because the graph is async, see §2). [src: Persistence note]

(warning) `@task`/`@entrypoint` durable caching **silently breaks under the LangGraph API server / `langgraph dev`** (server rejects the compile-time checkpointer and injects its own, invisible to task caching — issues #6559/#5790). SpecForge's CLI uses a compile-time checkpointer directly (not the API server), so this does not bite — but **do not** introduce `@task` caching expecting it to work on the managed server. The long research call is isolated in its own node (§5), which is the recommended separate-nodes pattern anyway. [src: Cautions note]

---

## 8 · Observability (LangSmith)

### Bootstrap
Env (before any code): `LANGSMITH_API_KEY=ls__…`, `LANGSMITH_TRACING=true`, `LANGSMITH_PROJECT=specforge-prod`. Python SDK reads `LANGSMITH_PROJECT`. (The `LANGCHAIN_PROJECT` fallback is a JS-SDK-only concern; Python is unaffected.) Code-side global default: `ls.configure(project_name=..., tags=[...], metadata={...})`. For per-run overrides use `ls.tracing_context(...)` — `configure()` is process-global and unsafe for concurrent overrides. [src: Tracing note]

Project buckets: `specforge-prod`, `specforge-staging`, `specforge-eval-{dataset}`, `specforge-dev-{user}`. `evaluate()`/`aevaluate()` auto-name their own experiment projects. [src: Tracing note]

### Per-invocation enrichment (RunnableConfig)
```python
config = {"run_id": uuid.uuid4(),       # MUST be uuid.UUID, str is silently dropped
          "run_name": "specforge-run",
          "tags": ["env:prod", "agent:specforge"],
          "metadata": {"git_sha": "...", "agent_version": "...", "perplexity_model": "sonar-deep-research"}}
```
`run_id`/`run_name` apply to the root span only; `tags`/`metadata` cascade to every child. Metadata keys must be JSON-serializable primitives. Tags are colon-namespaced (`node:judge`, `eval:grounding`). [src: Tracing note]

### I1 firewall made visible in the trace
The judge node is decorated `@ls.traceable` and projects an explicit input dict at the boundary — `research_context` is simply **absent**, plus a machine-queryable sentinel:
```python
@ls.traceable(run_type="chain", name="judge_node", tags=["node:judge"])
def judge(state, config: RunnableConfig) -> dict:
    judge_input = {"retrieved_standards": state["context_docs"],
                   "claim_under_review": state["draft"]}     # research_context intentionally absent
    rt = ls.get_current_run_tree()
    if rt:                                                   # weakref → guard for None
        rt.metadata["judge_input_keys"] = list(judge_input.keys())
        rt.metadata["research_context_excluded"] = True      # drift alarm
        rt.metadata["standards_doc_ids"] = [...]
    ...
```
`@traceable` logs `judge_input` as the span's `inputs`, so the firewall is visible by construction; the sentinel is the searchable assertion. [src: Tracing note] (I1)

### First appearance of `ungrounded`
Mark the judge span (where `ungrounded` first appears) with a searchable boolean + a `produces:ungrounded-claims` tag so you can filter the project to the exact step a recalled claim is caught. **There is no separate `grounding_audit` node — this is the same `judge_node` span from above:**
```python
# inside the SAME judge node (decorated @ls.traceable(name="judge_node", tags=["node:judge"]) above);
# add the tag "produces:ungrounded-claims" to that decorator. Stamp before the LLM call
# (or before returning the ABSTAIN verdict, §4):
ls.set_run_metadata(ungrounded_claims_first_appeared=True,
                    ungrounded_claims_count=len(ungrounded),
                    ungrounded_claim_ids=[...])
```
Filter LangSmith for `metadata.ungrounded_claims_first_appeared = true`. Stamp metadata on the **parent node span** (via `set_run_metadata` / `get_current_run_tree`) **before** the LLM call — there is no public API to retroactively update a child LLM span's metadata (#2505). [src: Tracing note]

(warning) `@traceable` in an **async** node (e.g. `deep_research`) needs event-loop context propagation; use `aevaluate` (not `evaluate`) when any node is async. [src: Tracing note] [§9]

---

## 9 · Evaluation

The eval validates the **judge's grounding/hallucination detection**. Positive class = the **ungrounded (flagged)** claim. Recall is prioritized (a missed ungrounded claim is the costly error); **target recall ≥ 0.85**. [src: Eval note]

### Labeled dataset schema + size
- **30 examples** baseline (range 25–50; below 20 variance dominates). Stratified: grounded-clean 8–10, mix(1–2 ungrounded) 10–15, majority-ungrounded 8–10, edge-cases 5–8. [src: Eval note]
- **Seed the dataset from `company_docs/_DEMO-CLAIMS.md`** — the authored answer key (draft claim → expected verdict → governing standard) is the gold-label source, NOT the inferred example I/O below. Its rows already give the strata: 4 grounded, 4 ungrounded (incl. the headline case + three other contradictions), and 1 coverage-gap. Expand to 30 around these seeds.
- The headline planted-recall case is **"rate limit 100 req/min"**, which is **ungrounded because it contradicts the ratified `ACME-SEC-004` (240 req/min)** — NOT because nothing governs rate-limiting. Retrieval returns SEC-004 (`grounding_matched=True`), so the judge must flag a claim that *contradicts* a retrieved standard, not merely one with no retrieved standard. Must land in `ungrounded` (gate (d)). [overview §What to watch]
- Include the separation-thesis **coverage-gap** case from the same sheet: "HIPAA-compliant for PHI audit controls" — no standard governs it → `coverage_gaps`, and it is exactly what `generate_research_query` should surface for the research channel to fill (without that context ever reaching the judge, I1).

```python
# per example
inputs  = {"draft_spec": str, "retrieved_docs": list[str],
           "claim_candidates": list[str],           # the exact claims to grade, in order
           "claim_candidate_ids": list[str]}        # stable id per candidate ("c0","c1",…); same length & order
outputs = {"gold_flags": list[int],          # 1=ungrounded, 0=grounded; positionally aligned to claim_candidates
           "ungrounded_claim_ids": list[str]}# ⊆ claim_candidate_ids; for exact-set match
metadata= {"difficulty": "easy|medium|hard", "claim_types": list[str], "source": str}
```
Gold lives in **`reference_outputs`** inside evaluators (NOT `outputs`). [src: Eval note]

### Upload
`ls_client.create_dataset(name, description)` then `ls_client.create_examples(dataset_name=..., examples=[{inputs, outputs, metadata}, ...])` (batch form; the positional `inputs=[]/outputs=[]` form is soft-deprecated). [src: Eval note]

### Judge eval-adapter (defines `grounding_judge_graph`; reconciles `JudgeVerdict` → eval I/O)

The eval isolates the **judge** (the unit under test), not the full `retrieve→…→finalize` graph. `grounding_judge_graph` is a **one-node `StateGraph`** wrapping the judge node, compiled with **no checkpointer** (eval needs no durability/HITL):

```python
class EvalJudgeState(TypedDict, total=False):
    draft: str                       # ← draft_spec
    context_docs: list[str]          # ← retrieved_docs
    claim_candidates: list[str]      # eval injects the claims to grade…
    claim_candidate_ids: list[str]   # …with stable ids (production omits both & self-extracts)
    grounding_matched: bool          # eval forces True (docs are always supplied)
    ungrounded: list[str]            # judge returns ungrounded CANDIDATE IDS in eval mode
    grounded_map: dict[str, str]

jb = StateGraph(EvalJudgeState)
jb.add_node("judge", judge); jb.add_edge(START, "judge"); jb.add_edge("judge", END)
grounding_judge_graph = jb.compile()                 # no checkpointer for eval
```

**Eval-mode judge contract.** When `claim_candidates` is present the judge grades *those* (not self-extracted claims) and returns `ungrounded` as the subset of `claim_candidate_ids` it deems ungrounded — same `JudgeVerdict` schema, ids in place of free text (the one mode difference; production leaves `claim_candidates` absent and returns claim text). It still reads `draft` + `context_docs` only (I1), and `grounding_matched=True` keeps the §4 ABSTAIN short-circuit from firing (the dataset always supplies `retrieved_docs`).

### Target function (maps eval `inputs` → judge state → eval `outputs`)
Emits `predicted_flags` (renamed from `gold_flags` to avoid the collision, see §2), derived **positionally** from the judge's ungrounded-id set:
```python
async def arun_judge(inputs: dict) -> dict:
    verdict = await grounding_judge_graph.ainvoke({
        "draft": inputs["draft_spec"],                       # draft_spec → draft
        "context_docs": inputs["retrieved_docs"],            # retrieved_docs → context_docs
        "claim_candidates": inputs["claim_candidates"],
        "claim_candidate_ids": inputs["claim_candidate_ids"],
        "grounding_matched": True,
    })
    ungrounded_ids = set(verdict["ungrounded"])              # ids in eval mode
    ids = inputs["claim_candidate_ids"]
    predicted_flags = [1 if cid in ungrounded_ids else 0 for cid in ids]  # one per candidate, in order
    assert len(predicted_flags) == len(inputs["claim_candidates"])        # guard the summary-evaluator zip
    return {"predicted_flags": predicted_flags,
            "ungrounded_claim_ids": [cid for cid in ids if cid in ungrounded_ids]}
```
(warning) Ensure the target emits **one flag per `claim_candidate`, in order** — the summary evaluator `zip`s predicted vs gold and silently truncates on length mismatch. Guard/assert equal length. [src: Eval note]

(The `predicted_flags` name diverges deliberately from the Eval note's verbatim code, which reads predicted from a mislabeled `gold_flags` field — a name collision we fix; do not "correct" it back.) [src: Eval note]

### Per-example evaluators
`exact_set_match(inputs, outputs, reference_outputs) -> list[dict]`: set-compare `outputs["ungrounded_claim_ids"]` vs `reference_outputs["ungrounded_claim_ids"]`; emit keys `jaccard_similarity` and `perfect_set_match` (1 if sets equal). [src: Eval note]

Optional LLM meta-judge via **openevals** (`from openevals.llm import create_llm_as_judge`; adapt `RAG_GROUNDEDNESS_PROMPT` for per-claim classification — adaptation marked INFERRED in the note). `LLMEvaluator` is deprecated. [src: Eval note]

### Summary evaluator (precision / recall / F1 of flagged-ungrounded)
`precision_recall_f1_summary(outputs, reference_outputs) -> list[dict]`: runs once after all examples; `zip` predicted vs gold per claim, accumulate TP/FP/FN (positive class = ungrounded), emit keys `precision`, `recall`, `f1_score`. (warning) Summary scores are absent from the UI on old SDKs (#830) — pin `langsmith>=0.2.0`. [src: Eval note]

### The `evaluate()` / `aevaluate()` call
`deep_research` is async → use **`aevaluate`**:
```python
from langsmith import aevaluate
await aevaluate(
    arun_judge, data="specforge-grounding-v1",
    evaluators=[exact_set_match],
    summary_evaluators=[precision_recall_f1_summary],
    experiment_prefix="grounding-judge", max_concurrency=8,
    num_repetitions=1,                 # judge is temp 0 + thinking OFF → deterministic → 1 rep
    metadata={"git_sha": "...", "judge_model": "claude-opus-4-8"},
)
```
[src: Eval note]

### Reproducibility for the non-deterministic judge
- **Ship Option A (temp 0, thinking OFF) → `num_repetitions=1`.** Deterministic, reproducible run-to-run; `num_repetitions` multiplies cost by N (30×N runs), so keep it at 1. [src: Eval note]
- Option B (thinking on) was rejected; if ever revived, `num_repetitions` is the only variance knob (5–10 reps). [src: Eval note]

---

## 10 · Risks log (priority-ranked scan)

Each footgun is stated inline in its body section with the fix; this is the priority view only. 🔴 = silent corruption / wrong output; 🟠 = degraded resilience; 🟡 = guarded by an existing body rule; 🔵 = future-mode only.

- 🔴 Side effects before `interrupt()` double-fire on resume (re-runs from node top) — §7
- 🔴 `try/except Exception` around `interrupt()` eats the `GraphInterrupt` — §7
- 🔴 Opus 4.7/4.8 removed `budget_tokens`/`temperature`/`top_p`/`top_k` → silent 400 (contradicts overview node 2) — §4
- 🔴 `with_structured_output` + thinking → `OutputParserException` (forced tool use blocked under thinking) — §4
- 🔴 Perplexity `choices` indexed without `[0]` (the Tool note's own bug) → `TypeError`/`KeyError` — §5
- 🔴 httpx ~5 s default timeout kills the multi-minute sync research call — §5
- 🔴 Timeout clears partial writes → `_perplexity_request_id` lost → second billable submit — §5
- 🔴 `InMemorySaver` loses all checkpoints on restart (durable/HITL unusable) — §3
- 🔴 FAISS L2-vs-cosine sign inversion; `DistanceStrategy.COSINE` silently no-ops — §6
- 🔴 `similarity_score_threshold` retriever double-filters (#21419) — §6
- 🔴 Indexing the top-level `_`-prefixed meta files (`_DEMO-CLAIMS.md` = eval answer key, `_SOURCES.md`) leaks gold labels into `context_docs` → corrupts grounding + eval (restrict corpus to the four subdirs) — §6
- 🟠 Reordering/conditionalizing `interrupt()` across deploys misroutes resume values (by index) — §7
- 🟠 Custom `retry_on` not falling through to `default_retry_on` drops the exclusion list — §5
- 🟠 Redundant `asyncio.timeout()` in a `TimeoutPolicy` node interferes with cancellation — §5
- 🟠 `try/except` swallowing transient errors defeats `RetryPolicy` — §5
- 🟠 Default `RetryPolicy` (max_attempts=3 + backoff) on a stuck pplx job → ~400 s wall-clock — §5
- 🟠 `deep_research` terminal failure HALTS the run by design (no fixture fallback, I7); CLI must surface it cleanly and not confuse it with a `GraphInterrupt` — §5, §7
- 🟠 `cleanup="incremental"` leaves withdrawn standards retrievable — §6
- 🟠 Embedding/normalization drift → silent query-time mismatch (manifest + fail-fast) — §6
- 🟠 `config["run_id"]` as `str` silently dropped (pass a `uuid.UUID`) — §8
- 🟠 `configure()` is process-global, unsafe for concurrent per-run overrides — §8
- 🟡 Two parallel writers of a no-reducer field → `InvalidUpdateError` — §2
- 🟡 `durability="exit"` loses in-flight work on a mid-graph crash — §3
- 🟡 `recursion_limit` is no graceful loop exit → `GraphRecursionError` — §2
- 🟡 `RetryPolicy` re-executes non-idempotent file writes (`finalize` temp-then-rename) — §4
- 🟡 Node `RetryPolicy` + `.with_retry()` double-retry an LLM call — §4
- 🟡 `get_current_run_tree()` is a weakref → may be `None` (guard before mutating) — §8
- 🟡 `zip(pred, gold)` truncates on length mismatch → corrupt TP/FP/FN — §9
- 🟡 `thread_id` > 255 chars overflows the DB column — §3
- 🟡 Reject not routed to `END` → `finalize` writes an **unapproved** spec to disk (gate on `state["approved"]`) — §7
- 🟡 No-match signal not plumbed → judge grades against empty `context_docs` and floods `ungrounded` (ABSTAIN on `grounding_matched is False`) — §6
- 🟡 Eval invokes a graph whose I/O ≠ `AgentState`/`JudgeVerdict` → use the §9 eval-adapter, do not run the full graph — §9
- 🔵 `@task` durable caching silently breaks under the LangGraph API server (#6559/#5790) — §7

---

## 11 · Project layout & run

```
specforge/
├── company_docs/                  # hand-written standards (EXISTS: api-design/ engineering/ house-standards/ security/)
├── outputs/                       # finalize writes spec.md here (created at runtime)
├── index/                         # prebuilt FAISS: index.faiss + index.pkl + index_manifest.json
├── src/specforge/
│   ├── state.py                   # AgentState TypedDict (§2)
│   ├── graph.py                   # builder, edges, compile (§2)
│   ├── config.py                  # MAX_REVISIONS, thresholds, model strings, constants
│   ├── nodes/
│   │   ├── retrieve.py            # §6
│   │   ├── generate_research_query.py  # §4 node 2
│   │   ├── deep_research.py       # §5  (+ retry/timeout; fail-loud, no fixture)
│   │   ├── draft.py               # §4
│   │   ├── judge.py               # §4 (+ JudgeVerdict, @traceable firewall sentinel §8)
│   │   ├── route_after_judge.py   # §2 pure-Python routers (route_after_judge + route_after_approval)
│   │   ├── revise.py              # §4
│   │   ├── human_approval.py      # §7 interrupt()
│   │   └── finalize.py            # §4 write_text
│   ├── retrieval/
│   │   ├── build_index.py         # FAISS build + manifest + corpus hash (§6)
│   │   └── search.py              # similarity_search_with_relevance_scores + GroundingResult (§6)
│   ├── observability.py           # ls bootstrap, tags/metadata (§8)
│   └── cli.py                     # astream_events v3 approve/reject/edit loop (§7)
├── eval/
│   ├── dataset.py                 # create_dataset + create_examples (§9)
│   ├── evaluators.py              # exact_set_match + precision_recall_f1_summary (§9)
│   └── run_eval.py                # aevaluate(...) (§9)
├── .env                           # keys (EXISTS, empty)
├── pyproject.toml / requirements.txt
└── specs/                         # 01-overview.spec.md, 02-build.spec.md (this file)
```

### Env / keys
`ANTHROPIC_API_KEY`, `PERPLEXITY_API_KEY`, `LANGSMITH_API_KEY`, `LANGSMITH_TRACING=true`, `LANGSMITH_PROJECT=specforge-prod`, `VOYAGE_API_KEY` (embedder).

### Pinned deps (pin exactly; checkpointer packages pinned SEPARATELY)
- `langgraph>=1.2` (needs `TimeoutPolicy`, `set_node_defaults`, `runtime.execution_info`)
- `langgraph-checkpoint-sqlite` (durable; `-postgres` if multi-replica) — **pin separately from `langgraph`** [§3, §10]
- `langchain>=1.x`, `langchain-core`, `langchain-community` (FAISS vectorstore + indexing API)
- `langchain-anthropic>=1.1.0`
- `langsmith>=0.2.0`, `openevals>=0.2.0`
- `faiss-cpu`, `voyageai` (embedder)
- `perplexityai` (SDK exception types §5), `httpx`
- `typing_extensions`, `pydantic`
- **Python 3.10+** (3.9 dropped in LangGraph/LangChain v1.0). [src: Cautions note]

### Run
```bash
# build the index once (committed thereafter)
python -m specforge.retrieval.build_index --docs company_docs/ --out index/
# run the agent (async, durable, HITL CLI)
python -m specforge.cli --requirement "Build a CSV bulk-upload endpoint for customer records"
# run the eval
python -m eval.run_eval
```

---

## 12 · Build plan for ultracode (ordered, parallelizable)

**Wave 0 — foundation (blockers; do first):**
- `T0.1` `state.py` — `AgentState` TypedDict (§2). *Blocks everything.*
- `T0.2` `config.py` — constants: `MAX_REVISIONS=2`, `RELEVANCE_THRESHOLD=0.75`, `MAX_CANDIDATES=10`, `MIN_RESULTS=1`, poll/timeout constants, model strings. *Blocks nodes.*
- `T0.3` `pyproject.toml`/`requirements.txt` + `.env.example` (§11). *Independent.*

**Wave 1 — leaf units (parallel after Wave 0):**
- `T1.1` `retrieval/build_index.py` + `search.py` + `GroundingResult` (§6). Deps: T0.2. *Independent of LLM nodes.*
- `T1.2` `nodes/deep_research.py` — node + `RetryPolicy`/`TimeoutPolicy`; on exhausted retries the node raises and the run HALTS — no `error_handler`, no fixture (I7/§5). Deps: T0.1, T0.2.
- `T1.3` `nodes/judge.py` — `JudgeVerdict` + `with_structured_output(method="json_schema")` + `@traceable` firewall sentinel + ABSTAIN short-circuit on `grounding_matched is False` + eval-mode candidate grading (§4, §6, §8, §9, I1). Deps: T0.1.
- `T1.4` `nodes/{generate_research_query,draft,revise}.py` — Claude calls; node 2 adaptive thinking (§4). Deps: T0.1, T0.2.
- `T1.5` `nodes/route_after_judge.py` (`route_after_judge` + `route_after_approval`) (§2, I2) + `nodes/finalize.py` (§4). Deps: T0.1.
- `T1.6` `nodes/retrieve.py` — wraps T1.1 search → `context_docs` + `grounding_matched`/`grounding_signal`/`best_score` (§6). Deps: T1.1.
- `T1.7` `observability.py` — ls bootstrap, tags/metadata scheme (§8). Deps: none.

**Wave 2 — integration (after the nodes exist):**
- `T2.1` `graph.py` — wire all nodes/edges, **both** conditional edges (`route_after_judge`, `route_after_approval`), compile with `SqliteSaver` (§2, §3). Deps: all of T1.x.
- `T2.2` `nodes/human_approval.py` (§7, I5). Deps: T0.1. *(Can start in Wave 1; integration-tested in Wave 2.)*
- `T2.3` `cli.py` — `astream_events` v3 approve/reject/edit loop, `durability="sync"` (§7). Deps: T2.1, T2.2.

**Wave 3 — eval (after graph compiles):**
- `T3.1` `eval/dataset.py` — 30-example stratified dataset incl. planted-recall case (§9). Deps: schema only.
- `T3.2` `eval/evaluators.py` — `exact_set_match` + `precision_recall_f1_summary` (§9). Deps: schema only. *Parallel with T3.1.*
- `T3.3` `eval/run_eval.py` — `grounding_judge_graph` (one-node judge wrapper) + `arun_judge` eval-adapter + `aevaluate(...)` (§9). Deps: T2.1, T3.1, T3.2.

**Verification gates:** (a) trace shows judge input = `context_docs` only, no `research_context` (I1); (b) revise loop exits at `revision_count==2` (I2); (c) `human_approval` has zero pre-interrupt side effects (I5); (d) planted "rate limit 100 req/min" case lands in `ungrounded`; (e) recall ≥ 0.85 on the eval; (f) a rejected run writes **no** `outputs/spec.md` (`route_after_approval`→END); (g) a no-standards-matched requirement yields a judge ABSTAIN, not a flooded `ungrounded`; (h) a `deep_research` failure after retries HALTS the run with a surfaced error and writes no spec — no fixture/canned research is ever produced (I7).

---

## 13 · Acceptance check

**Overview deferred items, all resolved in-body:** Perplexity schema §5, extended-thinking §4, structured-output method §4, checkpointer + durability §3, retrieval threshold + index versioning §6, eval dataset + harness §9. Invariants I1–I6 are each cited to their section in §1.

### Collected (warning) INFERRED / OPEN items

The OPEN items below are **DECIDED values carrying a post-build verification step** — the decision is made; confirm it against the pinned library / live API at build time (the overview explicitly sanctions this: "every version-pinned line is confirmed by the deep-research pass"). None is an open architectural question.

- **(OPEN) `langchain-anthropic` thinking surface** — decided: `thinking={"type":"adaptive"}` + `output_config={"effort":...}`. Confirm the kwarg names against the pinned version (API churned 2025-26): construct the node-2 model, send one request, verify no 400 and reasoning present. §4
- **(OPEN) Perplexity live schema** — decided: async `/v1/async/sonar`, `sonar-deep-research`, the enums in §5. Confirm model id, `reasoning_effort` enum, recency/mode params on the **async** endpoint, and citation/`search_results` shape against the live OpenAPI at `docs.perplexity.ai/api-reference/sonar-post`. §5
- **(OPEN) `json_schema` resolves to native structured output** — decided: `method="json_schema"`. Verify in a LangSmith trace the judge call is native structured output (not a forced tool call); watch v1.1.0 `ProviderStrategy`. §4
- **(OPEN) Embedder normalization** — decided: `voyage-3.5`, `normalize_L2=True`. Confirm the embedder emits unit-normalized vectors (the FAISS note's worked numbers assume it); also confirm whether `similarity_search_with_score` returns squared or non-squared L2 (the cosine relevance fn assumes non-squared). §6
- **(INFERRED) Async idempotency gap** — `_perplexity_request_id` does not survive a node timeout (partial writes cleared); documented, acceptable at take-home scale. Full fix = commit the id from an upstream node / `runtime.store`. §5
- **(NOTE) `override_relevance_score_fn`** — community practice, not an official `load_local` kwarg; verify against the installed `langchain-community`. §6
