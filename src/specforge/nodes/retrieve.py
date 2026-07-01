"""`retrieve` — FAISS similarity search over company standards (build spec §6).

The only non-generative call. Runs FIRST so the downstream research pull is
gap-driven (I3). Maps a `GroundingResult` onto state: `context_docs` (the
grounding authority, possibly empty), plus the no-match signal fields the judge
reads to decide whether to ABSTAIN.
"""

from __future__ import annotations

from ..retrieval.search import format_doc, search_standards
from ..state import AgentState


def retrieve(state: AgentState) -> dict:
    result = search_standards(state["requirement"])
    context_docs = [format_doc(doc) for doc, _score in result.documents]
    return {
        "context_docs": context_docs,
        "grounding_matched": result.matched,
        "grounding_signal": result.signal,
        "best_score": result.best_score,
    }
