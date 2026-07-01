"""`draft` — write the full spec (build spec §4 node 4).

Reads `requirement` + `research_context` + `context_docs`. Resets
`revision_count` to 0 (this is the start of a fresh revise↔judge cycle). Sonnet,
temp 0.6, thinking off.
"""

from __future__ import annotations

from ..llm import draft_model, message_text
from ..prompts import draft_messages
from ..state import AgentState


def draft(state: AgentState) -> dict:
    messages = draft_messages(
        state["requirement"],
        state.get("research_context", ""),
        state.get("context_docs", []),
    )
    response = draft_model().invoke(messages)
    return {"draft": message_text(response).strip(), "revision_count": 0}
