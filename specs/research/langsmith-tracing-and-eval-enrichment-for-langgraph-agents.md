# LangSmith Tracing & Eval Enrichment for LangGraph Agents

> **Target stack:** LangGraph + LangChain (langchain-anthropic) + LangSmith + FAISS + Perplexity API, Python, current stable releases (June 2026). All patterns below reference the LangSmith Python SDK ≥ 0.2.0 and the LangGraph Runnable-interface-compatible graphs. Pre-1.0 `LLMChain`/`SequentialChain` patterns are explicitly excluded.

***

## 1. Environment Bootstrap

Set these variables before any other code runs. `LANGSMITH_PROJECT` routes all traces to a named bucket; `LANGSMITH_TRACING=true` activates the SDK's background uploader.[^1]

```bash
export LANGSMITH_API_KEY=ls__<key>
export LANGSMITH_TRACING=true
export LANGSMITH_PROJECT=my-agent-prod   # override per run via tracing_context
```

`langsmith.configure()` is the code-side equivalent and sets the same context variables globally at startup:[^2]

```python
import langsmith as ls

ls.configure(
    project_name="my-agent-prod",
    tags=["env:prod"],
    metadata={"release": "v2.3.1"},
)
```

> **Gotcha:** `configure()` is process-global. For per-request overrides in a server, use `tracing_context` (§2.3) instead, which is thread/async-context-safe.[^3]

***

## 2. Attaching Run Names, Tags, and Metadata

### 2.1 At Graph Invocation via `RunnableConfig`

LangGraph graphs implement the LangChain `Runnable` interface and accept a `RunnableConfig` dict as their second positional argument in `invoke`, `ainvoke`, `stream`, and `astream_events`.[^4][^5]

```python
import uuid
from langchain_core.runnables import RunnableConfig

run_id = uuid.uuid4()

config: RunnableConfig = {
    "run_id": run_id,                      # must be uuid.UUID, not str
    "run_name": "research-agent-run-001",  # visible in LangSmith UI
    "tags": ["env:prod", "agent:research", "model:claude-opus-4-5"],
    "metadata": {
        "session_id": "sess-abc123",
        "user_id":    "usr-42",
        "dataset_version": "standards-v3-2026-06-30",
        "git_sha": "e38f04c",
        "perplexity_model": "sonar-pro",
    },
}

result = graph.invoke({"question": "..."}, config)
```

`run_id` and `run_name` apply only to the root span; `tags` and `metadata` cascade to every child span in that invocation. The LangSmith UI lets you filter traces by any metadata key-value pair or tag string.[^6][^5]

> **⚠️ Flux note:** The `run_id` field must be a `uuid.UUID` instance, not a plain string. Passing a string silently drops the custom ID in some SDK versions.[^4]

### 2.2 Inside a Node with `@traceable` and `set_run_metadata`

For sub-spans created within a node function, decorate with `@ls.traceable` or call `ls.set_run_metadata()` / `ls.get_current_run_tree()` after the fact.[^7][^8]

```python
import langsmith as ls

@ls.traceable(
    run_type="chain",
    name="judge_node",
    tags=["node:judge", "eval:grounding"],
    metadata={"node_role": "grounding-judge", "standards_only": True},
)
def judge_node(state: dict, config: RunnableConfig) -> dict:
    standards = state["retrieved_standards"]   # ONLY standards, never research_context

    # Dynamically stamp the exact list of standards doc IDs seen by this node
    rt = ls.get_current_run_tree()
    if rt:
        rt.metadata["standards_doc_ids"] = [d["id"] for d in standards]
        rt.metadata["standards_count"]   = len(standards)

    verdict = run_judge(standards)
    ungrounded = extract_ungrounded(verdict)

    # Signal the exact step where ungrounded_claims first materialises
    ls.set_run_metadata(
        ungrounded_claims_count=len(ungrounded),
        ungrounded_claims_first_appeared=True,   # searchable sentinel key
    )
    return {**state, "ungrounded_claims": ungrounded, "verdict": verdict}
```

`set_run_metadata(**kw)` merges kwargs into the **current** (parent) span's metadata and is the public, documented API for this purpose [^8]. `get_current_run_tree()` returns a `RunTree | None` (weakref-based; may be `None` if GC'd) [^9].

> **⚠️ Known limitation (March 2026):** There is no public API to retroactively update metadata on a *child* LLM run (e.g., the `ChatAnthropic` sub-span) from its parent node after the child completes. GitHub issue [#2505](https://github.com/langchain-ai/langsmith-sdk/issues/2505) tracks this. The workaround—accessing `LangChainTracer.run_map`—is internal and undocumented.[^10]

### 2.3 Dynamic Project Routing via `tracing_context`

Use `tracing_context` to override the project per invocation without touching environment variables. This is async-context-safe and works in FastAPI/asyncio servers.[^11][^3]

```python
with ls.tracing_context(
    project_name="research-agent-eval",
    tags=["eval-run"],
    metadata={"eval_experiment": "claude-opus-4-5-baseline-v3"},
):
    result = graph.invoke(inputs, config)
```

### 2.4 Project Naming Scheme

| Project bucket | Purpose |
|---|---|
| `{agent}-prod` | Live traffic traces |
| `{agent}-staging` | Pre-deploy smoke tests |
| `{agent}-eval-{dataset}` | Offline evaluation runs tied to a dataset |
| `{agent}-dev-{username}` | Per-engineer development traces |

Experiments created by `evaluate()` / `aevaluate()` generate their own auto-named projects inside LangSmith's **Datasets & Experiments** tab—distinct from the hand-crafted projects above—and link automatically to their dataset.[^12][^13]

***

## 3. Dataset Versioning

### 3.1 How Versioning Works

Every mutation to a dataset (add, update, delete examples) creates a new immutable snapshot, keyed by a UTC timestamp. Versions are viewable in the **Examples** tab of the LangSmith UI, which also shows the diff between any two versions.[^14]

### 3.2 Tagging a Version

Tag a specific snapshot with a human-readable label using `client.update_dataset_tag()`:[^15][^16]

```python
from langsmith import Client
from datetime import datetime, timezone

client = Client()

# Tag the snapshot that existed at a specific moment
client.update_dataset_tag(
    dataset_name="grounding-standards-v3",
    as_of=datetime(2026, 6, 1, 0, 0, 0, tzinfo=timezone.utc),
    tag="prod",   # moves tag if already assigned to a different version
)

# Tag the very latest version
latest_ver = client.read_dataset_version(
    dataset_name="grounding-standards-v3", tag="latest"
)
client.update_dataset_tag(
    dataset_name="grounding-standards-v3",
    as_of=latest_ver.as_of,
    tag="v3.1",
)
```

`update_dataset_tag` moves the tag if it was previously assigned to a different version. `read_dataset_version` resolves a tag → `DatasetVersion` with an exact `.as_of` timestamp.[^16][^15]

> **⚠️ Precision bug (fixed in recent SDK):** GitHub issue [#1399](https://github.com/langchain-ai/langsmith-sdk/issues/1399) reported that `listDatasetVersions` returned 6-digit fractional seconds while `listProjects` used fewer digits, causing version-equality checks to silently fail. Pin `langsmith >= 0.2.x` (post-fix) and use `read_dataset_version(tag=...)` to resolve an exact canonical timestamp before calling `update_dataset_tag`.[^17]

### 3.3 Recommended Dataset Naming Convention

```
{domain}-{topic}-v{major}
  grounding-standards-v3
  retrieval-bench-v1
  judge-calibration-v2
```

Tag lifecycle per dataset:
- `latest` — always the most recent snapshot (auto-managed by SDK)
- `prod` — the version currently powering production evaluations
- `v{major}.{minor}` — pinned release tags, e.g. `v3.1`, `v3.2`

***

## 4. Evaluation Experiments: Naming, Versioning, and Linking

### 4.1 `evaluate()` / `aevaluate()` Signature (SDK ≥ 0.2)

The LangSmith SDK v0.2 consolidated all evaluation paths into a single `evaluate()` / `aevaluate()` function. The key parameters for enrichment are:[^18]

```python
from langsmith import aevaluate, Client

client = Client()

results = await aevaluate(
    target,                        # graph, node, or callable
    data=client.list_examples(
        dataset_name="grounding-standards-v3",
        as_of="v3.1",              # ← pins the dataset version
    ),
    evaluators=[grounding_judge, citation_check],
    experiment_prefix="claude-opus-4-5-grounding",  # → UI name prefix
    description="Grounding eval on standards-v3.1 after prompt tweak #47",
    metadata={
        "dataset_tag": "v3.1",                     # human-readable cross-ref
        "agent_version": "v2.3.1",
        "git_sha": "e38f04c",
        "judge_model": "claude-opus-4-5",
        "prompt_version": "grounding-judge-p47",
    },
    max_concurrency=4,
)
```

`experiment_prefix` becomes the left-hand part of the auto-generated experiment name (appended with a random 8-char suffix by LangSmith). The `description` field renders as free-text in the Experiments table and is searchable.[^13][^18]

### 4.2 Experiment Naming Convention

```
{component}-{model-shortname}-{prompt-ver}-{dataset-ver}
  grounding-judge-opus45-p47-stdv31
  retrieval-sonarPro-q3-benchv1
  e2e-agent-opus45-v231
```

The random suffix appended by LangSmith uniquely identifies each run of the same experiment. Comparing two experiments in the UI requires them to share a dataset—this is how the side-by-side diff view unlocks.[^12]

### 4.3 Linking Experiments to Dataset Versions

Passing `client.list_examples(..., as_of="v3.1")` as `data` pins the experiment to that exact dataset snapshot. The experiment record in LangSmith stores the dataset ID and, because examples are immutable once created, the exact set of inputs/outputs is reproducible. To recover the version later:[^14]

```python
# Retrieve experiment metadata after the fact
project = client.read_project(project_name="claude-opus-4-5-grounding-abc12345")
print(project.metadata)   # contains dataset_tag, agent_version, git_sha, etc.
```

### 4.4 Evaluating Individual Nodes (Judge Node Isolation)

LangGraph exposes compiled nodes as `app.nodes["<name>"]`, which are themselves `Runnable` objects that `evaluate()` accepts directly:[^13]

```python
node_target = example_to_input | app.nodes["judge"]

node_results = await aevaluate(
    node_target,
    data=client.list_examples(dataset_name="grounding-standards-v3", as_of="v3.1"),
    evaluators=[standards_isolation_check],
    experiment_prefix="judge-node-iso-opus45-p47-stdv31",
    metadata={"node": "judge", "standards_only_enforced": True},
)
```

This runs and evaluates the judge node in isolation without executing the full graph, saving cost and enabling targeted regression tests on the judge's behaviour.

***

## 5. Making Two Facts Visible in Every Trace

### 5.1 Fact 1 — Judge Node Input Contains Only Retrieved Standards

The objective is to make it verifiable at-a-glance that `research_context` was **never** passed to the judge.

**Strategy: strip at node boundary + stamp metadata**

```python
@ls.traceable(
    run_type="chain",
    name="judge_node",
    tags=["node:judge"],
    metadata={"input_schema": "standards_only"},
)
def judge_node(state: AgentState, config: RunnableConfig) -> dict:
    # Explicit projection — research_context is intentionally absent
    judge_input = {
        "retrieved_standards": state["retrieved_standards"],
        "claim_under_review":  state["claim_under_review"],
    }
    # Stamp exactly which fields were passed (auditable in trace inputs)
    rt = ls.get_current_run_tree()
    if rt:
        rt.metadata["judge_input_keys"] = list(judge_input.keys())
        rt.metadata["research_context_excluded"] = True

    verdict = judge_llm.invoke(build_judge_prompt(judge_input))
    return {**state, "verdict": verdict}
```

Because `@traceable` logs `judge_input` as the span's **inputs**, a reviewer opening the LangSmith trace for `judge_node` sees the exact dict passed in—`research_context` is simply absent. The `research_context_excluded: True` metadata key provides an additional machine-queryable sentinel to alert if the schema ever drifts.[^7]

> **Community practice note:** Some teams additionally log a SHA-256 hash of `retrieved_standards` into metadata to tie the judge's input to a specific retrieval result, enabling audit without storing the full text.

### 5.2 Fact 2 — Step Where `ungrounded_claims` First Appears

**Strategy: dedicated sentinel metadata key + explicit run name**

```python
@ls.traceable(
    run_type="chain",
    name="grounding_audit_node",   # unique, searchable name in trace tree
    tags=["node:grounding-audit", "produces:ungrounded-claims"],
)
def grounding_audit_node(state: AgentState, config: RunnableConfig) -> dict:
    verdict = state.get("verdict", {})
    ungrounded = [
        claim for claim in verdict.get("claims", [])
        if not claim.get("grounded", True)
    ]

    # Stamp the sentinel on the span where the list first materialises
    ls.set_run_metadata(
        ungrounded_claims_first_appeared=True,   # searchable boolean sentinel
        ungrounded_claims_count=len(ungrounded),
        ungrounded_claim_ids=[c["id"] for c in ungrounded],
    )

    return {**state, "ungrounded_claims": ungrounded}
```

A reviewer can filter the LangSmith project for `metadata.ungrounded_claims_first_appeared = true` and land directly on the span that originated the list—without scrolling through node-by-node.[^6][^7]

***

## 6. Complete Metadata Taxonomy

The table below is the recommended production scheme. All keys should be JSON-serializable strings or primitives.

| Scope | Key | Example value | Purpose |
|---|---|---|---|
| Root trace | `session_id` | `"sess-abc123"` | Correlate multi-turn |
| Root trace | `user_id` | `"usr-42"` | User-level filtering |
| Root trace | `agent_version` | `"v2.3.1"` | Release tracking |
| Root trace | `git_sha` | `"e38f04c"` | Exact commit |
| Root trace | `dataset_version` | `"standards-v3.1"` | Human cross-ref |
| Root trace / eval | `environment` | `"prod"` / `"eval"` | Env separation |
| Root trace / eval | `perplexity_model` | `"sonar-pro"` | Model auditing |
| `judge_node` | `judge_input_keys` | `["retrieved_standards", "claim_under_review"]` | Isolation audit |
| `judge_node` | `research_context_excluded` | `True` | Machine-queryable sentinel |
| `judge_node` | `standards_doc_ids` | `["std-001", "std-002"]` | Retrieval traceability |
| `grounding_audit_node` | `ungrounded_claims_first_appeared` | `True` | Step-discovery sentinel |
| `grounding_audit_node` | `ungrounded_claims_count` | `3` | Quick filter metric |
| Experiment | `dataset_tag` | `"v3.1"` | Dataset version cross-ref |
| Experiment | `judge_model` | `"claude-opus-4-5"` | Evaluator auditing |
| Experiment | `prompt_version` | `"grounding-judge-p47"` | Prompt iteration |

***

## 7. End-to-End Wiring Example

```python
import uuid, langsmith as ls
from langsmith import Client, aevaluate
from langchain_core.runnables import RunnableConfig

# ── 1. Tag the dataset version to be evaluated ──────────────────────────
client = Client()
client.update_dataset_tag(
    dataset_name="grounding-standards-v3",
    as_of=client.read_dataset_version(
        dataset_name="grounding-standards-v3", tag="latest"
    ).as_of,
    tag="v3.1",
)

# ── 2. Production invocation with enriched config ───────────────────────
def invoke_with_tracing(question: str, session_id: str):
    config: RunnableConfig = {
        "run_id":   uuid.uuid4(),
        "run_name": f"research-agent-{session_id}",
        "tags":     ["env:prod", "agent:research"],
        "metadata": {
            "session_id":       session_id,
            "agent_version":    "v2.3.1",
            "git_sha":          "e38f04c",
            "dataset_version":  "standards-v3.1",
            "perplexity_model": "sonar-pro",
        },
    }
    with ls.tracing_context(project_name="research-agent-prod"):
        return graph.invoke({"question": question}, config)

# ── 3. Evaluation experiment pinned to dataset version v3.1 ─────────────
async def run_eval():
    return await aevaluate(
        lambda inputs: graph.invoke({"question": inputs["question"]}),
        data=client.list_examples(
            dataset_name="grounding-standards-v3",
            as_of="v3.1",
        ),
        evaluators=[grounding_judge, citation_check],
        experiment_prefix="e2e-opus45-p47-stdv31",
        description="Baseline eval after prompt tweak #47 on standards v3.1",
        metadata={
            "dataset_tag":     "v3.1",
            "agent_version":   "v2.3.1",
            "git_sha":         "e38f04c",
            "judge_model":     "claude-opus-4-5",
            "prompt_version":  "grounding-judge-p47",
        },
        max_concurrency=4,
    )
```

***

## 8. Setup Gotchas and Version-Specific Behaviour

| Issue | Detail | Mitigation |
|---|---|---|
| `run_id` type | Must be `uuid.UUID`; passing a `str` silently drops the custom ID [^4] | Always use `uuid.uuid4()` |
| `configure()` vs `tracing_context` | `configure()` is process-global and not safe for concurrent per-request overrides [^2] | Use `tracing_context` in servers |
| Child run metadata (post-call) | No public API to update an LLM child-run's metadata after it completes [^10] | Use `set_run_metadata()` on the parent node span; stamp before the LLM call |
| Dataset version timestamp precision | SDK bug [#1399]: 6-digit vs fewer-digit fractional seconds caused version-equality failures [^17] | Use `read_dataset_version(tag=...)` to resolve canonical `as_of` before tagging |
| `max_concurrency` default change | SDK 0.2 changed default from `None` (no limit) to `0` (no concurrency) [^18] | Always pass an explicit `max_concurrency` value |
| `experiment_prefix` name length | LangSmith appends a random 8-char suffix; keep prefixes under ~60 chars for UI readability | — |
| `LANGSMITH_PROJECT` env var (JS) | Only supported in JS SDK ≥ 0.2.16; older versions need `LANGCHAIN_PROJECT` [^19] | Python is unaffected; this note is relevant only if mixing SDKs |
| `@traceable` inside LangGraph node | Works correctly in sync nodes. In `async` nodes, ensure the event loop context propagates—use `aevaluate` (not `evaluate`) if any node is async [^13] | — |

***

## 9. Comparing Experiments in the UI

Two experiments are comparable in LangSmith's side-by-side view only when they share the same dataset. Using `list_examples(as_of=...)` for both ensures they pin to different versions of the **same** dataset object (same `dataset_id`), which satisfies this requirement. Name experiments with a common prefix (e.g., `e2e-opus45-*`) so the UI groups them automatically in the **Tests** tab.[^14][^12]

```python
# Experiment A: prompt v47, standards v3.1
await aevaluate(..., experiment_prefix="e2e-opus45-p47-stdv31", ...)

# Experiment B: prompt v48 (tweak), same dataset
await aevaluate(..., experiment_prefix="e2e-opus45-p48-stdv31", ...)
# Both appear in the same dataset's Tests tab; side-by-side diff is one click
```

To add new evaluators to an already-completed experiment without re-running the agent, pass the experiment name (including the auto-appended suffix) to `evaluate()` instead of a target function:[^20]

```python
from langsmith import evaluate

evaluate(
    "e2e-opus45-p47-stdv31-abc12345",   # existing experiment name
    evaluators=[new_citation_evaluator],
)
```

---

## References

1. [LangSmith Observability - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/observability)

2. [configure | langsmith - LangChain Reference](https://reference.langchain.com/python/langsmith/run_trees/configure)

3. [tracing_context | langsmith](https://reference.langchain.com/python/langsmith/run_helpers/tracing_context) - Python API reference for run_helpers.tracing_context in langsmith. Part of the LangChain ecosystem.

4. [langgraph-app/langgraph_docs/how-tos_run-id-langsmith.md at master · dkacz/langgraph-app](https://github.com/dkacz/langgraph-app/blob/master/langgraph_docs/how-tos_run-id-langsmith.md) - LangGraph application repository. Contribute to dkacz/langgraph-app development by creating an accou...

5. [Graph runs in LangSmith - GitHub Pages](https://langchain-ai.github.io/langgraph/how-tos/run-id-langsmith/) - Build reliable, stateful AI systems, without giving up control

6. [LangSmith's Latest Feature: Grouped Monitoring Charts](https://www.langchain.com/blog/grouped-monitoring-charts) - Compare LLM performance side-by-side with LangSmith's grouped monitoring charts. Track metrics acros...

7. [Add metadata and tags to traces - Docs by LangChain](https://docs.langchain.com/langsmith/add-metadata-tags)

8. [set_run_metadata | langsmith - LangChain Reference Docs](https://reference.langchain.com/python/langsmith/run_helpers/set_run_metadata) - Python API reference for run_helpers.set_run_metadata in langsmith. Part of the LangChain ecosystem.

9. [get_current_run_tree | langsmith - LangChain Reference Docs](https://reference.langchain.com/python/langsmith/run_helpers/get_current_run_tree) - Python API reference for run_helpers.get_current_run_tree in langsmith. Part of the LangChain ecosys...

10. [public method to update child run metadata from parent context ...](https://github.com/langchain-ai/langsmith-sdk/issues/2505) - Feature request. When using LangGraph nodes that invoke LLMs, there is no public API to add metadata...

11. [LangSmith Observability - Docs by LangChain](https://docs.langchain.com/oss/python/langchain/observability)

12. [evaluation](https://docs.langchain.com/langsmith/evaluation)

13. [How to evaluate a graph](https://docs.langchain.com/langsmith/evaluate-graph)

14. [Manage datasets - Docs by LangChain](https://docs.langchain.com/langsmith/manage-datasets) - LangSmith provides tools for managing and working with your datasets. This page describes dataset op...

15. [langsmith.client.Client.read_dataset_version#](https://langsmith-sdk.readthedocs.io/en/latest/client/langsmith.client.Client.read_dataset_version.html)

16. [update_dataset_tag | langsmith - LangChain Reference Docs](https://reference.langchain.com/python/langsmith/client/Client/update_dataset_tag) - Python API reference for client.Client.update_dataset_tag in langsmith. Part of the LangChain ecosys...

17. [Issue: Bug -> Querying Experiment by Dataset Version Error · Issue #1399 · langchain-ai/langsmith-sdk](https://github.com/langchain-ai/langsmith-sdk/issues/1399) - Issue you'd like to raise. When working on #1390 I came across the following bug. listDatasetVersion...

18. [evaluate | langsmith - LangChain Reference Docs](https://reference.langchain.com/python/langsmith/evaluation/_runner/evaluate) - Python API reference for evaluation._runner.evaluate in langsmith. Part of the LangChain ecosystem.

19. [Write traces to multiple...](https://docs.langchain.com/langsmith/log-traces-to-project)

20. [How to add evaluators to an existing experiment (Python only)](https://docs.langchain.com/langsmith/evaluate-existing-experiment)

