"""Judge firewall, ABSTAIN short-circuit, and eval-mode id grading (§4, §6, §9, I1)."""

import importlib

import pytest

# NB: `specforge.nodes.judge` the attribute is shadowed by the re-exported `judge`
# function in nodes/__init__, so fetch the actual module via importlib.
judge_mod = importlib.import_module("specforge.nodes.judge")
JudgeVerdict = judge_mod.JudgeVerdict
judge = judge_mod.judge


from specforge.config import JUDGE_STRUCTURED_METHOD


class _FakeStructured:
    def __init__(self, verdict, calls):
        self.verdict = verdict
        self.calls = calls

    def with_retry(self, **kwargs):
        return self

    def invoke(self, messages):
        self.calls.append(messages)
        return self.verdict


class _FakeModel:
    def __init__(self, verdict, calls):
        self.verdict = verdict
        self.calls = calls

    def with_structured_output(self, schema, method=None):
        assert method == JUDGE_STRUCTURED_METHOD
        return _FakeStructured(self.verdict, self.calls)


def _patch_model(monkeypatch, verdict):
    calls = []
    monkeypatch.setattr(judge_mod, "judge_model", lambda: _FakeModel(verdict, calls))
    return calls


def test_abstain_short_circuits_without_llm(monkeypatch):
    # grounding_matched=False ⇒ principled ABSTAIN, NO LLM call (§4/§6, gate g).
    def _boom():
        raise AssertionError("judge_model must NOT be called on the ABSTAIN path")

    monkeypatch.setattr(judge_mod, "judge_model", _boom)
    out = judge({"draft": "d", "context_docs": [], "grounding_matched": False})
    assert out["judge_notes"] == "ABSTAIN: no_standards_matched"
    assert out["ungrounded"] == [] and out["coverage_gaps"] == []


def test_production_mode_maps_verdict_to_state(monkeypatch):
    verdict = JudgeVerdict(
        ungrounded=["rate limit 100 req/min"],
        coverage_gaps=["HIPAA PHI audit controls"],
        grounded_map={"cursor pagination": "ACME-API-003"},
        notes="one contradiction, one gap",
    )
    _patch_model(monkeypatch, verdict)
    out = judge({"draft": "d", "context_docs": ["[ACME-API-003] ..."], "grounding_matched": True})
    assert out["ungrounded"] == ["rate limit 100 req/min"]
    assert out["coverage_gaps"] == ["HIPAA PHI audit controls"]
    assert out["grounded_map"] == {"cursor pagination": "ACME-API-003"}
    assert out["judge_notes"] == "one contradiction, one gap"


def test_eval_mode_filters_ids_to_real_candidates(monkeypatch):
    # Eval mode returns candidate ids; a hallucinated id ("c9") must be dropped.
    verdict = JudgeVerdict(ungrounded=["c0", "c9"], coverage_gaps=[], grounded_map={}, notes="")
    _patch_model(monkeypatch, verdict)
    out = judge(
        {
            "draft": "d",
            "context_docs": ["[ACME-SEC-004] ..."],
            "grounding_matched": True,
            "claim_candidates": ["rate 100", "mTLS"],
            "claim_candidate_ids": ["c0", "c1"],
        }
    )
    assert out["ungrounded"] == ["c0"]  # c9 filtered out


def test_eval_mode_maps_paraphrased_text_to_id(monkeypatch):
    # The model often returns claim TEXT instead of the id; it must still resolve
    # to the candidate id (else recall silently collapses, §9).
    verdict = JudgeVerdict(
        ungrounded=["Rate limit: 100 requests per minute (contradicts ACME-SEC-004, 240/min)"],
        coverage_gaps=[], grounded_map={}, notes="",
    )
    _patch_model(monkeypatch, verdict)
    out = judge({
        "draft": "d", "context_docs": ["[ACME-SEC-004] ..."], "grounding_matched": True,
        "claim_candidates": ["Rate limit: 100 requests per minute.", "Service-to-service calls use mTLS."],
        "claim_candidate_ids": ["c0", "c1"],
    })
    assert out["ungrounded"] == ["c0"]  # resolved from paraphrased text


def test_resolve_eval_ids_unit():
    r = judge_mod._resolve_eval_ids(
        ["c1", "offset pagination via page and limit", "totally unrelated hallucination"],
        ["Rate limit 100/min", "Pagination via page and limit (offset)."],
        ["c0", "c1"],
    )
    assert r == ["c1"]  # exact id c1 + text→c1 dedup; hallucination dropped


def test_firewall_judge_never_reads_research_context(monkeypatch):
    # Passing research_context in state must not change the graded messages: the
    # judge builds its prompt from draft + context_docs only (I1).
    verdict = JudgeVerdict(ungrounded=[], coverage_gaps=[], grounded_map={}, notes="clean")
    calls = _patch_model(monkeypatch, verdict)
    poison = "SECRET-RESEARCH-abc123 must never reach the judge"
    judge({"draft": "d", "context_docs": ["[ACME-API-004] ..."],
           "research_context": poison, "grounding_matched": True})
    rendered = repr(calls[0])
    assert poison not in rendered
