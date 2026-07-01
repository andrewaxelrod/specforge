"""The two pure-Python routers (build spec §2, I2).

The judge reports facts only; these routers own all pass/fail and write/no-write
policy. Termination is via the explicit `revision_count` counter + this
conditional edge — NEVER `recursion_limit` (which raises `GraphRecursionError`
instead of exiting gracefully).
"""

from __future__ import annotations

from typing import Literal

from ..config import MAX_REVISIONS
from ..state import AgentState


def route_after_judge(state: AgentState) -> Literal["revise", "human_approval"]:
    """Clean OR revisions exhausted → human; otherwise loop back to revise.

    "Clean" = nothing ungrounded and no coverage gaps. The ABSTAIN verdict (§4)
    returns empty `ungrounded`/`coverage_gaps`, so it reads as clean here and the
    human sees the abstention in `judge_notes` / the interrupt payload.
    """
    clean = not state.get("ungrounded") and not state.get("coverage_gaps")
    if clean or state.get("revision_count", 0) >= MAX_REVISIONS:
        return "human_approval"
    return "revise"


def route_after_approval(state: AgentState) -> Literal["finalize", "end"]:
    """Gate the file write on the human verdict.

    A rejected (or never-approved) run goes straight to END — no spec is written
    to disk. `approved` is a read field here, not merely a recorded verdict, so
    `finalize` only ever sees an approved or inline-edited draft.
    """
    return "finalize" if state.get("approved") else "end"
