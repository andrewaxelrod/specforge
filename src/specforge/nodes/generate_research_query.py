"""`generate_research_query` — gap-driven Deep Research query (build spec §4 node 2).

Reads `requirement` + `context_docs`, writes `research_query`. Runs Opus with
adaptive extended thinking (temperature is FORCED to 1 and must not be set — the
model factory omits it). Reading `context_docs` to scope the query is upstream
scoping, not a channel leak (I3): the standards shape the question; the judge
still only ever sees `context_docs`, never `research_context`.
"""

from __future__ import annotations

from ..llm import generate_research_query_model, message_text
from ..prompts import research_query_messages
from ..state import AgentState


def generate_research_query(state: AgentState) -> dict:
    messages = research_query_messages(state["requirement"], state.get("context_docs", []))
    response = generate_research_query_model().invoke(messages)
    return {"research_query": message_text(response).strip()}
