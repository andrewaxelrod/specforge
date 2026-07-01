"""`revise` — subtractive grounding-repair (build spec §4 node 6, I4).

Reads `draft` + `ungrounded` + `coverage_gaps` + `context_docs` — NEVER
`research_context`. Withholding research is what guarantees each pass can only
SHRINK `ungrounded` (no fresh well of best-practices to re-offend with), so the
bounded loop converges instead of exiting at the cap still dirty. Increments
`revision_count`. Sonnet, temp 0.3, thinking off.
"""

from __future__ import annotations

from ..llm import message_text, revise_model
from ..prompts import revise_messages
from ..state import AgentState


def revise(state: AgentState) -> dict:
    messages = revise_messages(
        state["draft"],
        state.get("ungrounded", []),
        state.get("coverage_gaps", []),
        state.get("context_docs", []),
    )
    response = revise_model().invoke(messages)
    return {
        "draft": message_text(response).strip(),
        "revision_count": state.get("revision_count", 0) + 1,
    }
