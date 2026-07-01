"""`human_approval` — read-and-interrupt HITL (build spec §7, I5).

I5: NO writes / external calls before `interrupt()`. LangGraph re-executes this
node FROM THE TOP on resume, so any side effect placed ahead of the interrupt
would double-fire. This node only reads state then interrupts — keep it that way.

`interrupt()` works by raising `GraphInterrupt`; NEVER wrap it in a bare
`try/except Exception` (that silently eats the interrupt). There is exactly ONE
`interrupt()` call here; keep it structurally static — resume values match
interrupts by positional index.
"""

from __future__ import annotations

from langgraph.types import interrupt

from ..state import AgentState


def human_approval(state: AgentState) -> dict:
    # Read-only payload — surfaces the best available draft + grounding findings.
    decision = interrupt(
        {
            "draft": state["draft"],
            "ungrounded": state.get("ungrounded", []),
            "coverage_gaps": state.get("coverage_gaps", []),
            "judge_notes": state.get("judge_notes", ""),
            # Surface the ABSTAIN case so the human reads "nothing governs this".
            "grounding_signal": state.get("grounding_signal", "standards_matched"),
        }
    )

    # Everything below runs ONLY after the human responds (post-resume).
    if decision is False:
        return {"approved": False}
    if isinstance(decision, dict):  # inline edit: {"draft": "..."}
        return {"approved": True, "draft": decision["draft"]}
    return {"approved": True}
