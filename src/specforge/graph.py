"""Graph assembly — nodes, edges, both routers, compile (build spec §2, §3).

Sequential graph with one bounded back-edge (revise→judge). No fan-out ⇒ no
super-step has two writers of the same field ⇒ no field needs a reducer
(last-write-wins).

Because `deep_research` is `async def`, the whole graph must be driven with
`ainvoke`/`astream`/`astream_events` (§2, §7 CLI).
"""

from __future__ import annotations

from typing import Optional

from langgraph.graph import END, START, StateGraph

from .nodes import (
    PPLX_RETRY,
    PPLX_TIMEOUT,
    deep_research,
    draft,
    finalize,
    generate_research_query,
    human_approval,
    judge,
    retrieve,
    revise,
    route_after_approval,
    route_after_judge,
)
from .state import AgentState


def build_graph(checkpointer: Optional[object] = None):
    """Build + compile the SpecForge graph. Attach the checkpointer at compile;
    every `ainvoke`/`astream` then reads/writes through it (§3)."""
    builder = StateGraph(AgentState)

    builder.add_node("retrieve", retrieve)
    builder.add_node("generate_research_query", generate_research_query)
    builder.add_node(
        "deep_research",
        deep_research,  # async, §5
        retry_policy=PPLX_RETRY,
        timeout=PPLX_TIMEOUT,
        # NO error_handler — on exhausted retries the node raises and the run
        # HALTS (no fixture fallback; never fabricate research). I7/§5.
    )
    builder.add_node("draft", draft)
    builder.add_node("judge", judge)
    builder.add_node("revise", revise)
    builder.add_node("human_approval", human_approval)
    builder.add_node("finalize", finalize)

    builder.add_edge(START, "retrieve")
    builder.add_edge("retrieve", "generate_research_query")
    builder.add_edge("generate_research_query", "deep_research")
    builder.add_edge("deep_research", "draft")
    builder.add_edge("draft", "judge")
    builder.add_conditional_edges(
        "judge",
        route_after_judge,
        {"revise": "revise", "human_approval": "human_approval"},
    )
    builder.add_edge("revise", "judge")  # back-edge; revise increments revision_count
    builder.add_conditional_edges(
        "human_approval",
        route_after_approval,
        {"finalize": "finalize", "end": END},  # rejected/unapproved → END, no spec on disk
    )
    builder.add_edge("finalize", END)

    return builder.compile(checkpointer=checkpointer)
