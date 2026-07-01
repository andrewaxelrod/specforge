# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

SpecForge turns a one-line business requirement into a **grounded, human-approved software spec**. It is a LangGraph agent (LangChain models/RAG, LangSmith tracing/eval) built around one thesis — **"ground, don't recall"** — enforced by a **firewall between two context channels**:

- **Company standards** (RAG over `company_docs/`) are the *only* grounding authority. The `judge` node sees these and nothing else.
- **External research** (Perplexity Sonar Deep Research) is *drafting input only*. It shapes *what* to build, never *how* the system must behave, and it **never reaches the judge**.

The firewall is the load-bearing design constraint. Before changing any node, know which channel it reads. Violating the firewall (letting `research_context` reach `judge` or `revise`) breaks the whole premise even if tests pass superficially.

Deep rationale lives in `specs/01-overview.spec.md` (why) and `specs/02-build.spec.md` (how, section-numbered `§1`–`§13`). Source comments cite those `§` numbers. `README.md` has the narrative + Mermaid graph; `use-case.md` / `tracibility.md` show one real end-to-end run.

## Commands

```bash
# install (editable is REQUIRED — see PROJECT_ROOT note below)
python -m venv .venv && source .venv/bin/activate
pip install -e .
cp .env.example .env      # fill ANTHROPIC_/PERPLEXITY_/VOYAGE_/LANGSMITH_ keys

# run the agent (async, durable, human-in-the-loop CLI)
python -m specforge.cli --requirement "Build a CSV bulk-upload endpoint for customer records"
# at the prompt: `approve` | `reject` | `edit {"draft": "..."}`  → on approve, spec lands in outputs/spec.md

# tests
pip install -e '.[dev]'
pytest -q                                   # all
pytest tests/test_integration.py -q         # one file (end-to-end graph, external I/O mocked)
pytest tests/test_judge.py::<name> -q       # one test
# pytest is configured (pyproject) with asyncio_mode=auto — async tests need no @mark

# grounding eval (isolates the judge, not the full graph)
python -m eval.dataset --dry-run            # build + validate the 30-example set locally (no upload)
python -m eval.dataset                      # upload dataset to LangSmith
python -m eval.run_eval                     # run eval; gate = recall >= 0.85 on flagging ungrounded claims

# FAISS index — PRE-BUILT and committed under index/. Rebuild ONLY if corpus or embedder changes:
python -m specforge.retrieval.build_index
```

There is no lint config and no Makefile. Docker: `docker build -t specforge .` then `docker run --rm -it --env-file .env -v "$PWD/outputs:/app/outputs" specforge --requirement "..."` (CLI is interactive, needs `-it`).

## Graph flow (`src/specforge/graph.py`)

`retrieve → generate_research_query → deep_research → draft → judge → {revise ↺ judge | human_approval} → {finalize | END}`

- Sequential with **one bounded back-edge** (`revise → judge`). No fan-out, so no super-step has two writers of a field → **no reducers** on `AgentState` (last-write-wins). Adding fan-out later would require `operator.add`/`add_messages` reducers or writes raise `InvalidUpdateError`.
- `deep_research` is `async def`, so **the whole graph must be driven with `ainvoke`/`astream`** (never sync `invoke`).
- Only two nodes touch the outside world: `deep_research` (network) and `finalize` (disk write). Everything else is model calls or pure Python.
- **The judge reports facts; Python routes.** `judge` emits a `JudgeVerdict` (`ungrounded`, `coverage_gaps`, `grounded_map`) and makes NO routing decision. `route_after_judge` / `route_after_approval` (pure Python, `nodes/route_after_judge.py`) own all pass/fail + write/no-write policy and the bounded loop. **Never move routing into a model.**

## Where things live, and the rule for changing them

- **`config.py` is the single source of every tunable** — model ids, temperatures, `max_tokens`, thresholds, timeouts, paths, `MAX_REVISIONS`. Nodes import from `config`; they never hard-code. Change a value here, not inline.
- **`llm.py` is the ONLY place `ChatAnthropic`/Voyage instances are built.** Add model construction here, not in nodes.
- **`prompts.py` holds all four prompt builders in one module** so the judge's grounding contract can't drift from the reviser that repairs against it. Edit grounding rules in one place.
- **`state.py` `AgentState`** is a flat, all-primitive `TypedDict`. The one boundary that matters: `research_context` is drafting fuel and must never reach `judge`; `context_docs` is the grounding authority.

## Non-obvious, load-bearing gotchas (span multiple files)

- **Firewall (I1).** `judge`/`revise` read `draft` + `context_docs` only — never `research_context`. `judge.py` also stamps a LangSmith sentinel (`research_context_excluded=True`) so the firewall is visible in the trace, not just the code.
- **`judge()` is annotated `dict`, NOT `AgentState`, on purpose.** LangGraph filters the state passed to a node *by its type annotation*. `AgentState` omits the eval-only `claim_candidates`/`claim_candidate_ids`, so annotating `judge` with it would silently strip them and force production mode inside the eval graph. Keep the `dict` annotation.
- **Opus 4.8 deprecated `temperature`** — passing any value (even 0) is a hard 400. The Opus nodes (`generate_research_query`, `judge`) pass NO temperature. `generate_research_query` runs adaptive extended thinking (which forces temp=1 and rejects `temperature`/`top_p`/`top_k`). Only the Sonnet nodes (`draft`, `revise`) set temperature.
- **Judge structured output uses `method="function_calling"`, not `json_schema`.** On Opus 4.8, `json_schema` routes through a client-side JSON text parser that intermittently emits a trailing comma → `OutputParserException` on ~15% of calls. Forced tool calling (valid only with thinking OFF) is parsed by the API and is immune. Determinism now rides on thinking-off + forced structured output (temp is no longer settable).
- **Retrieval L2-vs-cosine (`retrieval/search.py`).** Embeddings are unit-normalized (`normalize_L2=True`) so FAISS `IndexFlatL2` distance is cosine-equivalent; a relevance fn `cosine = max(0, 1 - D/2)` (D = *squared* L2) is injected **after** `load_local` (it doesn't accept `relevance_score_fn`). Uses `similarity_search_with_relevance_scores` + manual threshold — NOT the `similarity_score_threshold` retriever (double-filter bug #21419). `RELEVANCE_THRESHOLD = 0.40` is **calibrated for voyage-3.5 on this corpus** (the spec's inherited 0.75 is wrong for this embedder). Cast FAISS `numpy.float32` scores to builtin `float` before they enter state or the checkpointer's msgpack serde raises.
- **"No standards matched" → ABSTAIN, not error.** If retrieval finds nothing above threshold, `grounding_matched=False`; `judge` short-circuits to a principled ABSTAIN verdict with NO LLM call (grading against empty docs would manufacture false `ungrounded` flags). This is a first-class path — see `test_no_standards_matched_abstains`.
- **`deep_research` is fail-loud (I7).** No `@tool`, no fixture fallback, no `error_handler`. On exhausted retries / terminal FAILED / poll exhaustion it raises and the run HALTS — never substitute canned research. The node has a `RetryPolicy` + `TimeoutPolicy` (built in `nodes/deep_research.py`); the Claude nodes instead use `.with_retry()` in `llm.py`. Never apply both to one call (double-retry). It uses the `perplexityai` SDK async submit-and-poll job API (the spec's `/v1/async/sonar` endpoint doesn't exist).
- **`human_approval` must stay side-effect-free before `interrupt()` (I5).** LangGraph re-executes the node from the top on resume, so any write/call ahead of the interrupt double-fires. Keep the single `interrupt()` call structurally static (resume values match interrupts by positional index) and never wrap it in a bare `except Exception` (that eats `GraphInterrupt`).
- **Corpus scope (`config.CORPUS_SUBDIRS`, `retrieval/build_index.py`).** Index ONLY the four standards subdirs. The top-level `_`-prefixed files (`_DEMO-CLAIMS.md` = eval answer key, `_SOURCES.md`) must NEVER be embedded — doing so leaks gold labels into `context_docs` and corrupts both grounding and the eval. Rebuilding the index requires `VOYAGE_API_KEY`; the committed `index/index_manifest.json` is validated at load time and mismatches (embedder/normalization drift) fail fast.
- **`PROJECT_ROOT = parents[2]` of `config.py`.** The committed FAISS index, `company_docs/`, `outputs/`, and the sqlite checkpoint are all resolved relative to it — which is why the package must be installed **editable** (`pip install -e .`). A normal install relocates the package into site-packages and `PROJECT_ROOT` points where none of that data exists.
- **Durability.** CLI uses `AsyncSqliteSaver` with `durability="sync"` (every super-step durable before the next). `thread_id` is constant across the approve/reject/edit loop so the runtime loads the right checkpoint; iteration 1 passes a plain dict, later ones a `Command(resume=...)`. Interrupts surface as a `__interrupt__` entry in the updates stream, not an exception — an actual exception escaping the run is the fail-loud `deep_research` path.
- **Eval isolates the judge**, not the full graph (`eval/run_eval.py` wraps `judge` in a one-node `StateGraph`, no checkpointer). In eval mode the judge grades supplied `claim_candidates` and returns ungrounded *ids*; production self-extracts claims and returns claim *text*. `num_repetitions=1` because thinking-off + forced structured output makes the verdict stable.

## Invariants the tests enforce (`tests/`)

I1 firewall · I2 bounded loop / Python owns policy · I3 retrieve-before-research · I4 revise is research-blind · I5 HITL side-effect-free before interrupt · I6 no tools (control flow is graph edges, not model tool-calls) · I7 all models live / fail-loud. When editing a node, keep its invariant intact — the integration tests (`test_integration.py`) exercise the real compiled graph with external I/O mocked and assert these directly.
