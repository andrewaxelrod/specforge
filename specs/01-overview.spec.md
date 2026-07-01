# SpecForge — High-Level Overview

> A LangGraph agent that turns a rough business requirement into a reviewable software spec — grounded in company standards, informed by gap-targeted external research, and signed off by a human.

## The idea
**SpecForge turns a one-line business ask into a review-ready spec, using two information channels at different trust levels: research is input, company standards are the only grounding authority.** One rule enforces this — *ground, don't recall*: every claim about how the system must behave has to trace to a company standard, and the judge checks only against those standards, never against research. The two are kept separate, so even a good external best practice gets flagged until a standard backs it. Research can shape *what* to build, but it can never decide *how* the system behaves.

**Why RAG.** Grounding only means something if "trace to a standard" is a real operation. RAG is what makes it real: retrieval puts your actual standards in front of the drafter and the judge, so a convention claim can be checked against a named source instead of trusted from the model's memory. That memory is exactly where hallucinated rules come from — the model emits a plausible-sounding house rule it doesn't have. RAG kills that by giving every convention claim something concrete to bind to; no retrieved standard, no grounding, flagged.

**Why Perplexity Deep Research.** Same goal, other channel. The drafter still has to write the *what* — domain edge cases, security/regulatory angles your standards don't cover — and if it fills those from parametric memory, it hallucinates them too: confident, current-sounding, made up. Perplexity replaces that guess with sourced, live-retrieved context and inline citations, so the draft is built from real external material instead of the model's recall. It's not there to make the spec "smarter" — it's there so the model isn't inventing the external context it needs.

The through-line: **both channels exist to replace parametric recall with retrieved sources** — RAG for the rules we ground against, Perplexity for the context we draft from — and they stay firewalled so research can't sneak an unratified claim past the judge.

## The flow at a glance

```mermaid
flowchart LR
    START([__start__]) --> retrieve[retrieve company standards]
    retrieve --> genq[generate research query]
    genq --> research[Perplexity Deep Research]
    research --> draft[draft spec]
    draft --> judge[judge: grounding check]
    judge -->|grounded OR max_revisions| human[human approval]
    judge -->|ungrounded AND under limit| revise[revise spec]
    revise --> judge
    human --> finalize[write spec.md]
    finalize --> END([__end__])
```

**One line to remember:** *pull the company's rules → spot what they don't cover → research only those gaps → draft → check every convention traces to a rule → revise if it doesn't → human signs off → write the file.*

**Why standards come first.** Retrieval runs *before* research so the research pull is **gap-driven**. The model reads what the company already governs, then asks Deep Research only for what's missing — domain context, external patterns, security/regulatory angles the standards are silent on — instead of dumping a generic brief the draft has to wade through. Reading `context_docs` to *scope* the query is not a channel leak: it's the standards shaping the question, one-directional and upstream of grounding. The invariant that matters is unchanged — `research_context` never reaches the judge.

## What travels through the graph (state)

A single flat state object, all primitives so the LangSmith trace diffs read cleanly:

`requirement` · `research_query` · `research_context` · `context_docs` · `draft` · `ungrounded` · `coverage_gaps` · `grounded_map` · `judge_notes` · `revision_count` · `approved` · `final_output`

Implemented as a flat `TypedDict` — every field is a primitive with last-write-wins update semantics, so no field needs a custom reducer.

The one boundary that matters: **`research_context` is drafting fuel; `context_docs` is grounding authority.** `context_docs` may *scope* the research query, but `research_context` never flows the other way — the judge only ever sees `context_docs`.

## Persistence

A checkpointer is **required**, not optional. It snapshots state after every super-step, and that single mechanism does double duty:

- it's what lets `human_approval`'s `interrupt()` pause and later resume via `Command(resume=...)`, and
- it's what makes the multi-minute `deep_research` call **durable across a crash** — the run resumes from the last checkpoint at a node boundary instead of restarting the whole graph.

Dev uses `MemorySaver` (in-process); a durable run uses `SqliteSaver` or `PostgresSaver`. Exact durability mode is a build-spec decision.

---

## The nodes, in order

### 1 · `retrieve`
- **Reads:** `requirement`
- **Engine:** embeddings only (no LLM) — Voyage `voyage-3.5`, `k=4`
- **Does:** FAISS similarity search over the hand-written company standards in `company_docs/`. Runs first, so the downstream research pass can target what's missing.
- **Writes:** `context_docs`
- **Why it's here:** the **grounding authority** — the only context the judge is allowed to check against. Retrieval quality isn't the point; being the single source of truth, *and being known before we research*, is.
- **Planned refinement:** add a score threshold so a genuine "no standard applies" case returns empty / a low-confidence flag instead of four weak matches — otherwise the judge can't tell "nothing governs this" from "weak match," floods `ungrounded`, and hands a dirty draft to the human (build-spec detail).

### 2 · `generate_research_query`
- **Reads:** `requirement` + `context_docs`
- **Engine:** `claude-opus-4-8`, extended thinking on (token budget; temperature forced to 1)
- **Does:** reads the ask alongside the retrieved standards, identifies what the standards **don't** cover, and writes one focused Deep Research query aimed at those gaps — external best practices, edge cases, and security/regulatory angles a spec author needs that aren't already governed.
- **Writes:** `research_query`
- **Why it's here:** gap-driven beats generic. Scoping the query against the standards keeps the external pull targeted at what's actually missing, not a broad domain dump. This is the one node where reasoning genuinely matters and reproducibility doesn't — there's no eval on it and it feeds a non-deterministic research call — so it gets the strongest model with thinking on.

### 3 · `deep_research`
- **Reads:** `research_query`
- **Engine:** Perplexity `sonar-deep-research`, `reasoning_effort=high`, temp 0.2
- **Does:** calls the Perplexity Deep Research API and stores the synthesized brief. (For demos and tests, loads a cached fixture instead of a live multi-minute call; `reasoning_effort=low` if hit live.)
- **Writes:** `research_context`
- **Why it's here:** The fuel channel wants depth and recency — exactly what a deep-research model is built for. Sonar Deep Research autonomously runs multi-step retrieval, reading and evaluating across many sources before synthesizing one report, and it pulls live web data at query time, so the patterns it returns reflect the field's current state rather than a training snapshot. It's API-native with inline citations — a single API call whose provenance the human can spot-check later. This isn't a bet on raw model intelligence (the draft and judge reasoning is Claude's job); it's the right mechanism for gathering current external context.
- **Live-call policy:** the live path needs a timeout + bounded retry that degrades to the cached fixture on failure — so the fixture is the fallback, not only a demo shortcut. Signal "degraded mode" in state so the trace and downstream nodes reflect it (build-spec detail).

### 4 · `draft`
- **Reads:** `requirement` + `research_context` + `context_docs`
- **Engine:** `claude-sonnet-4-6`, temp 0.6
- **Does:** writes a full spec against a fixed section template (Problem, Scope, User Stories, Functional/Non-Functional Requirements, API Sketch, Data Model, Edge Cases, Acceptance Criteria, Open Questions). Resets `revision_count` to 0.
- **Writes:** `draft`
- **Why it's here:** the generator. It gets both context channels — external research to be smart, company standards to be correct.

### 5 · `judge` — the heart of the system
- **Reads:** `draft` + `context_docs` (**never** `research_context`)
- **Engine:** `claude-opus-4-8`, temp 0, native `json_schema` structured output
- **Does:** audits every *convention-level* claim ("how it must behave" re security, validation, API contracts, auditing). For each: grounded in a retrieved standard, or invented? Also lists any applicable standard the draft missed. Reports facts only — it makes **no routing decision**.
- **Writes:** `ungrounded`, `coverage_gaps`, `grounded_map`, `judge_notes`
- **Why it's here:** this is "ground, don't recall" made executable. A carve-out protects user-driven *what* requirements ("upload CSV") from being flagged — only convention-level *how* claims need grounding.

### ◆ Decision point · `route_after_judge`
- **Reads:** `ungrounded`, `coverage_gaps`, `revision_count`
- **Engine:** pure Python (no LLM)
- **Does:** if the draft is clean (nothing ungrounded, no gaps) **or** revisions are exhausted (`MAX_REVISIONS = 2`) → go to the human. Otherwise → revise.
- **Why it's here:** the judge reports; the *router* owns pass/fail policy. Grounding is binary, so there's no magic threshold to defend — and the revision cap guarantees the loop terminates no matter what the judge does.

### 6 · `revise`
- **Reads:** `draft` + `ungrounded` + `coverage_gaps` + `context_docs` (**not** `research_context` — see note)
- **Engine:** `claude-sonnet-4-6`, temp 0.3
- **Does:** redrafts to address the flagged items, increments `revision_count`, and loops back to `judge`.
- **Writes:** updated `draft`, `revision_count`
- **Why it's here:** the cycle. This is the thing a plain LangChain chain structurally can't do — a real loop with a bounded exit.
- **Note — revise is subtractive grounding-repair, not open generation.** It works from the existing draft + the flag list against company standards only. If it could see `research_context`, it would have a well of plausible best-practices to *re-offend* with — round 2 finds a *new* ungrounded set and the loop exits at the cap still dirty. Withholding research here means each pass can only *shrink* `ungrounded`. (Temp 0.3, below `draft`'s 0.6, for the same reason: stay close to the existing draft, change only what's flagged.)

### 7 · `human_approval`
- **Reads:** `draft`, `ungrounded`, `coverage_gaps`, `judge_notes`
- **Engine:** `interrupt()` (no LLM)
- **Does:** surfaces the best available draft plus the grounding findings to the CLI and blocks. The human approves, rejects, or hand-edits inline; the run resumes with `Command(resume=...)`.
- **Writes:** `approved`, possibly an edited `draft`
- **Why it's here:** real human-in-the-loop, not a yes/no toggle. The human always sees the *best* draft — either grounded, or the closest the agent got before exhausting auto-revision.
- **Resume gotcha:** on `Command(resume=...)`, LangGraph **re-executes this node from the top** — any side effect placed *before* the `interrupt()` call would double-fire. This node is safe because it only reads state and interrupts before the human responds; keep it that way (no writes or external calls ahead of the interrupt).

### 8 · `finalize`
- **Reads:** approved `draft`
- **Engine:** direct file write (no LLM, no tool — `Path("outputs/spec.md").write_text(draft)`)
- **Does:** writes the approved spec to `outputs/spec.md`.
- **Writes:** `final_output`
- **Why it's here:** the deliverable lands on disk. The only node that writes a file.

---

## Model configuration

| # | Node | Engine / model | Temp | Thinking | max_tokens | Structured |
|---|------|----------------|------|----------|------------|------------|
| 1 | `retrieve` | embeddings (Voyage) | — | — | — | — |
| 2 | `generate_research_query` | `claude-opus-4-8` | 1 (forced) | **on (budget)** | 2048 | no |
| 3 | `deep_research` | Perplexity `sonar-deep-research` | 0.2 | `reasoning_effort: high` | ~5000 | no |
| 4 | `draft` | `claude-sonnet-4-6` | 0.6 | off | 6000 | no |
| 5 | `judge` | `claude-opus-4-8` | **0** | off | 3000 | **yes** (`json_schema`) |
| — | `route_after_judge` | pure Python | — | — | — | — |
| 6 | `revise` | `claude-sonnet-4-6` | 0.3 | off | 6000 | no |
| 7 | `human_approval` | `interrupt()` | — | — | — | — |
| 8 | `finalize` | file write (`write_text`) | — | — | — | — |

**Two hard constraints:**

1. **Extended thinking forces `temperature = 1`** — you can't set a low temp and think at once. That's why node 2 runs at temp 1 (acceptable: there's no eval on it and it feeds a non-deterministic research call anyway), while the **judge** stays at temp 0 with thinking off so its verdicts — and therefore the eval pass-rate — are reproducible run-to-run. (In `langchain-anthropic`, "thinking on" means setting an extended-thinking *token budget*, not an "adaptive" mode; the exact param surface is pinned in the build spec.)
2. **The judge uses native structured output:** `with_structured_output(JudgeVerdict, method="json_schema")`. Guaranteed schema, no function-calling fallback. (The method string — `json_schema` vs `function_calling` / `json_mode` — has moved across versions; confirm the current one in the build spec.)

**Deep Research knobs (node 3):** `reasoning_effort=high` for the real pull (thoroughness is the point of the fuel channel); `search_recency_filter="month"` so external "best practices" stay current; `search_mode="academic"` if the domain is regulatory/research-heavy. Keep the returned citations — useful provenance, but **not** grounding authority.

**Embeddings:** `retrieve` is the only non-generative model call. Voyage (`voyage-3.5`) is Anthropic's recommended family, and used in past with great success.

**The shape of the system:** four nodes make a Claude call (`generate_research_query`, `draft`, `judge`, `revise`), `deep_research` calls the Perplexity API, `retrieve` is an embedding lookup, and `route_after_judge` / `human_approval` / `finalize` are plain Python. Only two nodes touch the outside world — `deep_research` (network) and `finalize` (disk) — and every external call happens at a fixed, known point because control flow is owned entirely by the graph's edges and the router. **There are no LangChain tools and no model-driven tool-calling, by design.** Tool-calling makes control flow depend on the model reliably *choosing* and *emitting* well-formed calls — and that dependency degrades fast on lower-end models (malformed args, wrong or skipped calls). Encoding the flow in the graph's edges removes the dependency entirely: reliability rides on deterministic Python, not on model quality. That's what lets SpecForge run the cheaper Sonnet tier on `draft` / `revise` without paying for it in robustness. Nothing here needs the model to choose a call anyway, so `@tool` / `bind_tools` / `ToolNode` would add ceremony and a failure surface for no benefit.

**Judge determinism tradeoff:** ship **Option A** (temp 0, no thinking) for a reproducible eval. Only if you observe the judge missing subtle ungrounded claims, switch to **Option B** — thinking on (temp forced to 1), `max_tokens ~8000` — which buys reasoning at the cost of run-to-run variance; then your eval needs multiple samples per case to stay meaningful.

---

## What to watch in a LangSmith trace

Every node, LLM call, retrieval, and the Perplexity call is logged automatically. The two reads that tell the whole story:

- **The judge's input** — `context_docs` only, never `research_context`. `context_docs` now feeds more nodes (it scopes the research query too), which makes this *the* line to watch: `research_context` must never appear in the judge's input. That single fact is what protects the separation thesis.
- **`ungrounded: [...]`** appearing in a step delta — the moment a recalled-not-grounded requirement gets caught. On the planted-recall case (a draft asserting "rate limit 100 req/min" with no supporting standard), this is the headline result.

---

## To confirm in the build spec

These are intentionally deferred — each is a version-pinned API detail or a conscious design decision, **not** an open question about the architecture:

- **Perplexity Sonar Deep Research schema** — confirm `sonar-deep-research`, the `reasoning_effort` values, `search_recency_filter`, `search_mode="academic"`, and the citation field shape against the live API.
- **Extended-thinking exposure** — how `langchain-anthropic` takes the thinking token budget, and the temp=1 coupling.
- **Structured-output method string** — current value for `with_structured_output` (`json_schema` vs `function_calling` / `json_mode`).
- **Checkpointer + durability mode** — `MemorySaver` for dev vs `SqliteSaver` / `PostgresSaver` for durable, and which durability mode.
- **Retrieval threshold + index versioning** — the score-threshold value and the "no standards matched" signal; prebuilt-and-committed vs runtime-built FAISS index, with the embedding model pinned for reproducible evals.
- **Eval dataset + harness** — dataset size and gold labels, the evaluator metrics, and the `evaluate()` wiring (the deep-research pass designs this in full).

> Per the project's own *ground, don't recall* rule: the architecture above is settled, but every version-pinned line is confirmed by the deep-research pass before it hardens into the build spec — research is input, not authority.