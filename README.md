# SpecForge

Turn a one-line business requirement into a **grounded, human-approved software spec.**
A LangGraph agent drafts against gap-targeted external research, then grounds every
convention-level claim against your company's own standards before a human signs off.

The whole system is one rule — **ground, don't recall** — enforced across two channels at
different trust levels:

- **Company standards** (RAG over your house docs) are the *only* grounding authority. The
  judge checks against these and nothing else.
- **External research** (Perplexity Deep Research) is *drafting input only*. It shapes *what*
  to build, never *how* the system must behave.

The channels are **firewalled**: research never reaches the judge, so even a good external
best practice is flagged until a ratified standard backs it. That firewall is the thesis —
and it's visible in the LangSmith trace, not just the code.

Built on **LangGraph** (state + control flow), **LangChain** (model calls + embeddings/RAG),
and **LangSmith** (tracing + grounding eval). Full rationale in
[`specs/01-overview.spec.md`](specs/01-overview.spec.md); the build spec is
[`specs/02-build.spec.md`](specs/02-build.spec.md).

**👉 See it actually run.** [`use-case.md`](use-case.md) showcases one real end-to-end run — the
question asked, a high-level walkthrough of what happened, and the exact spec it produced.
[`tracibility.md`](tracibility.md) is the complete step-by-step LangSmith trace of that same run
(input → every node's full input/output → the delivered spec).

## Quickstart

```bash
# 1 · install
python -m venv .venv && source .venv/bin/activate
pip install -e .

# 2 · configure keys
cp .env.example .env      # fill ANTHROPIC_, PERPLEXITY_, VOYAGE_, LANGSMITH_ keys

# 3 · run — async, durable, human-in-the-loop CLI
python -m specforge.cli --requirement "Build a CSV bulk-upload endpoint for customer records"
```

At the approval prompt, type `approve`, `reject`, or `edit {"draft": "..."}`. On approve, the
spec lands in `outputs/spec.md`.

The FAISS index (244 standards, `voyage-3.5`) is **pre-built and committed** under `index/`.
Rebuild only if the corpus or embedder changes: `python -m specforge.retrieval.build_index`.

Grounding eval (deterministic; targets recall ≥ 0.85 on flagging ungrounded claims) and tests:

```bash
python -m eval.dataset            # build + upload the 30-example dataset to LangSmith
python -m eval.run_eval
pip install -e '.[dev]' && pytest -q
```

## Graph

```mermaid
flowchart TD
    START([__start__]) --> R[retrieve<br/>company standards]
    R --> Q[generate_research_query]
    Q --> D[deep_research<br/>Perplexity Sonar]
    D --> F[draft]
    F --> J{judge<br/>grounding audit}
    J -->|clean · or revisions maxed| H{human_approval}
    J -->|ungrounded · under limit| V[revise]
    V --> J
    H -->|approve| Z[finalize<br/>write outputs/spec.md]
    H -->|reject · no spec| E([__end__])
    Z --> E
```

*Firewall: `deep_research` output feeds `draft`/`revise` but **never** the `judge` — the judge
only ever sees the retrieved company standards.*

| Node | Engine | Role |
|------|--------|------|
| `retrieve` | Voyage `voyage-3.5` + FAISS | grounding authority; threshold retrieval with a "no standards matched" → ABSTAIN signal |
| `generate_research_query` | `claude-opus-4-8` (adaptive thinking) | gap-driven research query, scoped against the standards |
| `deep_research` | Perplexity `sonar-deep-research` | live external context; **fail-loud, no fixture fallback** |
| `draft` / `revise` | `claude-sonnet-4-6` | generate / research-blind grounding-repair |
| `judge` | `claude-opus-4-8` (deterministic structured output) | grounding audit; reports facts only, ABSTAINs when nothing governs the ask |
| `route_after_judge` / `route_after_approval` | pure Python | own all pass/fail + write/no-write policy |
| `human_approval` | `interrupt()` | approve / reject / edit |
| `finalize` | `write_text` | the only file write; reached only on approval |

## Design notes — what I chose, and why

- **Two firewalled channels (*ground, don't recall*).** Hallucinated house-rules come from a
  model's parametric memory, so every convention claim must trace to a *retrieved* standard
  (RAG), and the judge is only allowed to see those standards. Research is a separate channel
  that fills domain and edge-case context — keeping it out of the judge is what stops an
  unratified "best practice" from passing as a company rule.
- **Retrieve before research.** Standards are pulled *first* so the research query is
  gap-driven: it asks Perplexity only for what the standards don't already govern, instead of
  a generic domain dump the draft has to wade through.
- **The judge reports; Python routes.** The judge emits facts (`ungrounded`, `coverage_gaps`)
  and makes no routing decision. A pure-Python router owns pass/fail and the bounded revise
  loop (`MAX_REVISIONS = 2`), so the loop always terminates and policy never rides on model mood.
- **Revise is research-blind.** The repair step sees the flagged draft + standards, never the
  research — so each pass can only *shrink* the ungrounded set instead of re-offending with
  fresh, plausible-sounding claims.
- **No tools, by design.** Control flow lives entirely in graph edges + routers, not in
  model-emitted tool calls. That removes the "did the model choose the right call" failure
  surface and lets the cheaper Sonnet tier run `draft`/`revise` without costing robustness.
  Only two nodes touch the outside world — `deep_research` (network) and `finalize` (disk) —
  both at fixed points.
- **Real human-in-the-loop.** `human_approval` uses LangGraph `interrupt()` over a durable
  checkpointer, so a run pauses for a human and resumes exactly where it stopped — and the
  multi-minute research call survives a crash.
- **Right model per node.** Opus for judgment (`generate_research_query`, `judge`), Sonnet for
  generation (`draft`, `revise`), embeddings-only for `retrieve`. The judge runs
  deterministically (thinking off, forced structured tool-call — *not* `json_schema`, which
  intermittently emitted malformed JSON on Opus 4.8) so the eval pass-rate is reproducible
  run-to-run.
- **Live, never stubbed.** Every node hits its real service; a terminal research failure halts
  the run rather than fabricating research. A full live run — the question, what happened, and the
  exact spec produced — is in [`use-case.md`](use-case.md), with the complete step-by-step
  LangSmith trace (input → every node → output) in [`tracibility.md`](tracibility.md).

**Invariants the tests enforce** (`tests/`): **I1** firewall · **I2** bounded loop / Python owns
policy · **I3** retrieve-before-research · **I4** revise is research-blind · **I5** HITL
side-effect-free before interrupt · **I6** no tools · **I7** all models live.

## What I'd improve with more time
- **Prompts** Need to be optimized to cover more edge cases - Prompt Engineering
- **Human eyes on Vibe Coding** Because of time most of this code was vibe coded from a spec that was human reviewed - many areas need more human eyes / in the loop
- **Sharper retrieval.** Standards are embedded whole-document; chunking + a reranker and
  per-topic threshold calibration would beat one global 0.40 cutoff and tighten what reaches
  the judge.
- **A dedicated live smoke test for the Perplexity path** — it's the one true external
  dependency and the slowest, most failure-prone call, so it deserves its own end-to-end check
  separate from the mocked graph tests.
- **Richer eval.** Grounding recall is measured on a synthetic 30-example set; I'd add
  end-to-end evals over real drafts and track precision (false-flag rate), not just recall.
- **Token streaming + a thin web UI** for the approval gate. The CLI streams node-level
  progress today; draft-token streaming and an inline edit surface would make the HITL step
  far more demo-able.
- **Runtime PII guardrails.** The corpus already defines a PII / data-classification standard;
  enforcing it as an input/output redaction pass (a listed nice-to-have) would close the loop.
- **Optional deep-judge mode.** Ship the reproducible temp-off judge by default, with a
  thinking-on variant + multi-sample eval for teams that want to catch subtler ungrounded claims.
