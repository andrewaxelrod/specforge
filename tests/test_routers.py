"""Routers own pass/fail + write/no-write policy (build spec §2, I2, gates b/f)."""

from specforge.config import MAX_REVISIONS
from specforge.nodes.route_after_judge import route_after_approval, route_after_judge


def test_clean_draft_goes_to_human():
    assert route_after_judge({"ungrounded": [], "coverage_gaps": [], "revision_count": 0}) == "human_approval"


def test_ungrounded_under_limit_revises():
    assert route_after_judge({"ungrounded": ["x"], "coverage_gaps": [], "revision_count": 0}) == "revise"


def test_coverage_gap_under_limit_revises():
    assert route_after_judge({"ungrounded": [], "coverage_gaps": ["y"], "revision_count": 1}) == "revise"


def test_loop_exits_at_max_revisions_even_when_dirty():
    # Gate (b): the revise loop exits at revision_count == MAX_REVISIONS.
    state = {"ungrounded": ["x"], "coverage_gaps": [], "revision_count": MAX_REVISIONS}
    assert route_after_judge(state) == "human_approval"


def test_abstain_reads_as_clean():
    # ABSTAIN returns empty ungrounded/coverage_gaps ⇒ routes to human.
    assert route_after_judge({"ungrounded": [], "coverage_gaps": [], "revision_count": 0}) == "human_approval"


def test_approved_goes_to_finalize():
    assert route_after_approval({"approved": True}) == "finalize"


def test_rejected_goes_to_end():
    # Gate (f): a rejected run writes NO spec — routes to END, not finalize.
    assert route_after_approval({"approved": False}) == "end"


def test_missing_approval_goes_to_end():
    assert route_after_approval({}) == "end"
