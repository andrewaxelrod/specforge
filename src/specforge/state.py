"""AgentState — the flat, all-primitive graph state (build spec §2).

`TypedDict` (not Pydantic): no per-update validation overhead, and it is the
canonical LangGraph state type. The graph is sequential with a single bounded
back-edge, so no super-step ever has two writers of the same field — hence
last-write-wins and **no reducers**. Introducing fan-out later would require
`operator.add` / `add_messages` reducers, else two parallel writers of a
no-reducer field raise `InvalidUpdateError`.

The one boundary that matters (I1 firewall): `research_context` is drafting
fuel and NEVER reaches the judge; `context_docs` is the grounding authority.
"""

from __future__ import annotations

from typing import Literal, Optional

from typing_extensions import TypedDict


class AgentState(TypedDict, total=False):
    # ── inputs / pipeline ──────────────────────────────────────────────
    requirement: str  # the one-line ask (input)
    research_query: str  # gap-driven query  (generate_research_query writes)
    research_context: str  # Perplexity brief  (deep_research writes) — NEVER seen by judge (I1)
    context_docs: list[str]  # retrieved standards (retrieve writes) — grounding authority
    draft: str  # current spec        (draft/revise write)

    # ── grounding signal (retrieve writes; judge reads to ABSTAIN) — §6 ─
    grounding_matched: bool  # False ⇒ no standard above threshold ⇒ judge ABSTAINs
    grounding_signal: Literal["standards_matched", "no_standards_matched"]
    best_score: Optional[float]  # top candidate relevance (for LangSmith threshold calibration)

    # ── judge outputs ─────────────────────────────────────────────────
    ungrounded: list[str]  # convention claims with no backing standard
    coverage_gaps: list[str]  # applicable standards the draft missed
    grounded_map: dict[str, str]  # claim → standard id that grounds it
    judge_notes: str  # human-readable judge summary

    # ── control / HITL ────────────────────────────────────────────────
    revision_count: int  # bounded loop counter (draft resets to 0; revise +=1)
    approved: bool  # human verdict
    final_output: str  # path written (finalize writes)

    # ── deep_research idempotency (retry safety) — §5 ──────────────────
    # NO degraded/research_source fields: deep_research has no fixture fallback;
    # a terminal failure halts the run (fail loud, I7/§5).
    _perplexity_request_id: Optional[str]  # internal idempotency key (see §5 caveat)


# ── eval-only judge state (build spec §9) ──────────────────────────────
# The eval isolates the judge and injects the exact claims to grade. Production
# leaves `claim_candidates`/`claim_candidate_ids` absent and self-extracts claims;
# in eval mode the judge grades the supplied candidates and returns ungrounded
# *ids* instead of free text. It still reads `draft` + `context_docs` only (I1).
class EvalJudgeState(TypedDict, total=False):
    draft: str  # ← draft_spec
    context_docs: list[str]  # ← retrieved_docs
    claim_candidates: list[str]  # eval injects the claims to grade…
    claim_candidate_ids: list[str]  # …with stable ids (production omits both)
    grounding_matched: bool  # eval forces True (docs are always supplied)
    ungrounded: list[str]  # judge returns ungrounded CANDIDATE IDS in eval mode
    coverage_gaps: list[str]
    grounded_map: dict[str, str]
    judge_notes: str
