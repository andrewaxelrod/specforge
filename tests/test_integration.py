"""End-to-end graph runs with external I/O mocked (build spec §12 gates b/f/g/h).

Exercises the REAL compiled graph — topology, both routers, the bounded
revise↔judge loop, interrupt/resume HITL, and the fail-loud deep_research path —
with retrieval, Perplexity, and Claude stubbed so no network/keys are needed.
"""

import importlib

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

# The node functions are re-exported in nodes/__init__ under the same names as
# their submodules, so `import specforge.nodes.retrieve` resolves to the function.
# Fetch the actual modules via importlib to monkeypatch their globals.
dr_mod = importlib.import_module("specforge.nodes.deep_research")
draft_mod = importlib.import_module("specforge.nodes.draft")
genq_mod = importlib.import_module("specforge.nodes.generate_research_query")
judge_mod = importlib.import_module("specforge.nodes.judge")
retrieve_mod = importlib.import_module("specforge.nodes.retrieve")
revise_mod = importlib.import_module("specforge.nodes.revise")
from specforge import config
from specforge.graph import build_graph
from specforge.nodes.judge import JudgeVerdict
from specforge.retrieval.search import GroundingResult

pytestmark = pytest.mark.asyncio


# ── fakes ──────────────────────────────────────────────────────────────
class _Resp:
    def __init__(self, text):
        self.content = text


class _Chat:
    def __init__(self, text):
        self._text = text

    def invoke(self, messages):
        return _Resp(self._text)


class _StructuredChat:
    def __init__(self, verdict):
        self._verdict = verdict

    def with_structured_output(self, schema, method=None):
        return self

    def with_retry(self, **kwargs):
        return self

    def invoke(self, messages):
        return self._verdict


def _wire(monkeypatch, *, matched=True, docs=("[ACME-SEC-004] rate limit 240/min",), verdict, tmp_path):
    """Stub every external call in the graph; route finalize to a temp file."""
    def fake_search(requirement):
        return GroundingResult(
            query=requirement,
            matched=matched,
            documents=[(object(), 0.9)] if matched else [],  # docs count only
            best_score=0.9 if matched else 0.1,
            signal="standards_matched" if matched else "no_standards_matched",
        )

    # retrieve maps GroundingResult → state; give it real strings via format_doc stub.
    monkeypatch.setattr(retrieve_mod, "search_standards", fake_search)
    monkeypatch.setattr(retrieve_mod, "format_doc", lambda d: docs[0])

    monkeypatch.setattr(genq_mod, "generate_research_query_model", lambda: _Chat("gap query"))
    monkeypatch.setattr(draft_mod, "draft_model", lambda: _Chat("DRAFT BODY"))
    monkeypatch.setattr(revise_mod, "revise_model", lambda: _Chat("REVISED BODY"))
    monkeypatch.setattr(judge_mod, "judge_model", lambda: _StructuredChat(verdict))

    async def fake_call(query, runtime=None):
        return {"answer": "RESEARCH FUEL", "citations": [], "search_results": []}

    monkeypatch.setattr(dr_mod, "_call_perplexity", fake_call)

    monkeypatch.setattr(config, "OUTPUT_SPEC_PATH", tmp_path / "spec.md")


def _clean_verdict():
    return JudgeVerdict(ungrounded=[], coverage_gaps=[], grounded_map={}, notes="clean")


def _dirty_verdict():
    return JudgeVerdict(ungrounded=["rate limit 100 req/min"], coverage_gaps=[], grounded_map={}, notes="dirty")


async def test_clean_run_approve_writes_spec(monkeypatch, tmp_path):
    _wire(monkeypatch, verdict=_clean_verdict(), tmp_path=tmp_path)
    graph = build_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t-approve"}}

    result = await graph.ainvoke({"requirement": "Build an API"}, config=cfg)
    assert "__interrupt__" in result  # paused at human_approval

    final = await graph.ainvoke(Command(resume=True), config=cfg)  # approve
    spec = tmp_path / "spec.md"
    assert spec.exists() and spec.read_text() == "DRAFT BODY"
    assert final["final_output"] == str(spec)


async def test_reject_writes_no_spec(monkeypatch, tmp_path):
    # Gate (f): a rejected run terminates without writing outputs/spec.md.
    _wire(monkeypatch, verdict=_clean_verdict(), tmp_path=tmp_path)
    graph = build_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t-reject"}}

    await graph.ainvoke({"requirement": "Build an API"}, config=cfg)
    final = await graph.ainvoke(Command(resume=False), config=cfg)  # reject

    assert not (tmp_path / "spec.md").exists()
    assert final.get("approved") is False
    assert "final_output" not in final


async def test_revise_loop_bounds_at_max_revisions(monkeypatch, tmp_path):
    # Gate (b): an always-dirty judge loops exactly MAX_REVISIONS times then stops.
    _wire(monkeypatch, verdict=_dirty_verdict(), tmp_path=tmp_path)
    graph = build_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t-loop"}}

    result = await graph.ainvoke({"requirement": "Build an API"}, config=cfg)
    assert "__interrupt__" in result  # reached human despite staying dirty

    snapshot = await graph.aget_state(cfg)
    assert snapshot.values["revision_count"] == config.MAX_REVISIONS  # == 2
    assert snapshot.values["ungrounded"]  # handed to human still flagged


async def test_no_standards_matched_abstains(monkeypatch, tmp_path):
    # Gate (g): a no-match requirement yields ABSTAIN, not a flood of false flags.
    _wire(monkeypatch, matched=False, docs=(), verdict=_dirty_verdict(), tmp_path=tmp_path)
    graph = build_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t-abstain"}}

    result = await graph.ainvoke({"requirement": "Recommend a catering vendor"}, config=cfg)
    snapshot = await graph.aget_state(cfg)
    assert "__interrupt__" in result
    assert snapshot.values["judge_notes"] == "ABSTAIN: no_standards_matched"
    assert snapshot.values["ungrounded"] == []  # no flood


async def test_deep_research_failure_halts_run_no_spec(monkeypatch, tmp_path):
    # Gate (h): a terminal deep_research failure halts the run; no spec written.
    _wire(monkeypatch, verdict=_clean_verdict(), tmp_path=tmp_path)

    async def boom(query, runtime=None):
        raise RuntimeError("perplexity down")  # non-retryable → propagates immediately

    monkeypatch.setattr(dr_mod, "_call_perplexity", boom)
    graph = build_graph(InMemorySaver())
    cfg = {"configurable": {"thread_id": "t-fail"}}

    with pytest.raises(RuntimeError, match="perplexity down"):
        await graph.ainvoke({"requirement": "Build an API"}, config=cfg)

    assert not (tmp_path / "spec.md").exists()  # no canned research, no spec
