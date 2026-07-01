"""`finalize` — plain file write, no tool (build spec §4, I6).

Reached ONLY on approval (`route_after_approval` sends rejected/unapproved runs
straight to END), so this never lands an unapproved draft on disk. No `@tool`,
no LLM, no `ToolNode.handle_tool_errors` safety net — `PermissionError`/`OSError`
surface via normal Python and propagate out of the graph.
"""

from __future__ import annotations

from .. import config
from ..state import AgentState


def finalize(state: AgentState) -> dict:
    path = config.OUTPUT_SPEC_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state["draft"], encoding="utf-8")
    return {"final_output": str(path)}
