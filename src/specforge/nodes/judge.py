"""`judge` — grounding/hallucination audit (build spec §4, §6, §8, §9; I1).

This is where the I1 firewall lives, three ways:
  1. In code: the node reads `draft` + `context_docs` only; `research_context`
     is never referenced.
  2. In the trace: the `@traceable` span is fed an EXPLICIT projection
     (`judge_input`) so `research_context` is absent by construction, plus a
     machine-queryable sentinel `research_context_excluded=True`.
  3. The judge reports facts only (a `JudgeVerdict`); it makes NO routing
     decision — `route_after_judge` owns that (I2).

Two modes share the schema and the grounding rules:
  * production: self-extract convention claims from the draft; `ungrounded`
    holds claim TEXTS.
  * eval (`claim_candidates` present): grade the supplied candidates;
    `ungrounded` holds candidate IDS. Only difference between the modes.

ABSTAIN short-circuit (§4/§6): if `grounding_matched is False` (retrieve found
no standard above threshold) the judge returns a principled ABSTAIN verdict with
NO LLM call — grading against empty `context_docs` would only manufacture false
`ungrounded` flags (the "flood").
"""

from __future__ import annotations

import re
from typing import Optional

from pydantic import BaseModel, Field

from ..config import JUDGE_STRUCTURED_METHOD
from ..llm import judge_model
from ..prompts import judge_eval_messages, judge_messages
from ..state import AgentState

try:  # tracing is optional at runtime; the firewall-in-code holds regardless.
    import langsmith as ls
except ImportError:  # pragma: no cover
    ls = None


class JudgeVerdict(BaseModel):
    """Structured-output target (NOT graph state). Judge reports facts only."""

    ungrounded: list[str] = Field(
        default_factory=list,
        description="Convention claims lacking a backing standard (claim text, or candidate ids in eval mode).",
    )
    coverage_gaps: list[str] = Field(
        default_factory=list,
        description="Applicable areas the retrieved standards are entirely silent on (research territory).",
    )
    grounded_map: dict[str, str] = Field(
        default_factory=dict,
        description="claim → grounding standard id.",
    )
    notes: str = Field(default="", description="Human-readable summary; no routing field.")


_DOC_ID_RE = re.compile(r"^\[([^\]]+)\]")
_NORM_RE = re.compile(r"[^a-z0-9 ]+")


def _norm(text: str) -> str:
    """Lowercase + strip punctuation + collapse whitespace, for tolerant matching."""
    return " ".join(_NORM_RE.sub(" ", str(text).lower()).split())


def _resolve_eval_ids(
    raw_ungrounded: list, claim_candidates: list[str], claim_candidate_ids: list[str]
) -> list[str]:
    """Map the judge's eval-mode `ungrounded` to candidate IDS, robustly.

    The model inconsistently returns candidate ids OR paraphrased claim text even
    with an explicit prompt. A text answer must NOT be silently dropped (that
    tanks recall, §9), so we resolve each item to a candidate id: exact-id match
    first, else normalized substring match against the candidate text. Dedupe,
    preserve order.
    """
    id_set = set(claim_candidate_ids)
    norm_candidates = [(_norm(c), cid) for c, cid in zip(claim_candidates, claim_candidate_ids)]
    resolved: list[str] = []
    for item in raw_ungrounded:
        s = str(item).strip()
        if s in id_set:  # already a candidate id
            resolved.append(s)
            continue
        ni = _norm(s)
        for nc, cid in norm_candidates:  # match paraphrased text ↔ candidate
            if nc and (nc in ni or ni in nc):
                resolved.append(cid)
                break
    seen: set[str] = set()
    return [c for c in resolved if not (c in seen or seen.add(c))]


def _doc_ids(context_docs: list[str]) -> list[str]:
    """Recover standard ids from the `[<id>] ...` prefix `format_doc` writes."""
    ids: list[str] = []
    for doc in context_docs:
        m = _DOC_ID_RE.match(doc.strip())
        if m:
            ids.append(m.group(1))
    return ids


def _abstain() -> dict:
    """Principled no-LLM verdict when nothing governs the requirement (§4)."""
    return {
        "ungrounded": [],
        "coverage_gaps": [],
        "grounded_map": {},
        "judge_notes": "ABSTAIN: no_standards_matched",
    }


def _stamp_firewall(context_docs: list[str], draft: str) -> None:
    """Make the I1 firewall visible + searchable on the judge span (§8)."""
    if ls is None:
        return
    rt = ls.get_current_run_tree()  # weakref → may be None
    if rt is not None:
        rt.metadata["judge_input_keys"] = ["retrieved_standards", "claim_under_review"]
        rt.metadata["research_context_excluded"] = True  # drift alarm
        rt.metadata["standards_doc_ids"] = _doc_ids(context_docs)


def _stamp_ungrounded(ungrounded: list[str]) -> None:
    """Mark the exact step where `ungrounded` first appears (§8).

    `set_run_metadata` stamps the parent (judge) span; guard on an active run tree
    so it is a clean no-op when tracing is off (it only warns otherwise)."""
    if ls is None or ls.get_current_run_tree() is None:
        return
    ls.set_run_metadata(
        ungrounded_claims_first_appeared=True,
        ungrounded_claims_count=len(ungrounded),
        ungrounded_claim_ids=list(ungrounded),
    )


def _run_judge(
    draft: str,
    context_docs: list[str],
    grounding_matched: bool,
    claim_candidates: Optional[list[str]],
    claim_candidate_ids: Optional[list[str]],
) -> dict:
    """Firewall-safe judge body. Only `draft` + `context_docs` inform grading (I1)."""
    # Stamp the firewall sentinel first, so it is present even on the ABSTAIN path.
    _stamp_firewall(context_docs, draft)

    # ABSTAIN short-circuit — no LLM call, principled verdict.
    if not grounding_matched:
        _stamp_ungrounded([])
        return _abstain()

    eval_mode = bool(claim_candidates)
    if eval_mode:
        messages = judge_eval_messages(draft, context_docs, claim_candidates, claim_candidate_ids or [])
    else:
        messages = judge_messages(draft, context_docs)

    # .with_retry() covers a transient structured-output hiccup (an occasional
    # malformed tool payload) so a single bad decode never crashes the run (§4:
    # .with_retry() owns in-node LLM transient errors; no node RetryPolicy here).
    structured = judge_model().with_structured_output(
        JudgeVerdict, method=JUDGE_STRUCTURED_METHOD
    ).with_retry(stop_after_attempt=3)
    verdict = structured.invoke(messages)
    data = verdict if isinstance(verdict, dict) else verdict.model_dump()

    ungrounded = list(data.get("ungrounded", []))
    if eval_mode and claim_candidate_ids is not None:
        # Resolve ids OR paraphrased claim text → candidate ids (the model is
        # inconsistent about which it returns); a dropped text answer would tank
        # recall. Also filters hallucinated ids by construction (§9).
        ungrounded = _resolve_eval_ids(ungrounded, claim_candidates or [], claim_candidate_ids)

    _stamp_ungrounded(ungrounded)
    return {
        "ungrounded": ungrounded,
        "coverage_gaps": list(data.get("coverage_gaps", [])),
        "grounded_map": dict(data.get("grounded_map", {})),
        "judge_notes": data.get("notes", ""),
    }


# Wrap the judge body in a traceable "judge_node" span. The decorator logs the
# body's arguments as the span inputs — none of which is `research_context` — and
# the tags let LangSmith filter to the exact ungrounded-detection step.
if ls is not None:
    _run_judge = ls.traceable(  # type: ignore[assignment]
        run_type="chain",
        name="judge_node",
        tags=["node:judge", "produces:ungrounded-claims"],
    )(_run_judge)


def judge(state: dict) -> dict:
    """Graph node: project firewall-safe inputs, grade, map verdict → state.

    Annotated `dict` (not `AgentState`): LangGraph filters the state passed to a
    node BY ITS TYPE ANNOTATION. `AgentState` intentionally omits the eval-only
    `claim_candidates`/`claim_candidate_ids` (§2), so annotating with it would
    strip them before the node runs — silently forcing production mode inside the
    eval graph. `dict` passes the full channel state, so eval mode fires (§9).
    """
    context_docs = state.get("context_docs", [])
    draft = state.get("draft", "")
    # Default matches production intent: matched iff we actually retrieved docs.
    grounding_matched = state.get("grounding_matched", bool(context_docs))
    return _run_judge(
        draft,
        context_docs,
        grounding_matched,
        state.get("claim_candidates"),
        state.get("claim_candidate_ids"),
    )
