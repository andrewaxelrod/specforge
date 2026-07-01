"""deep_research resilience predicate + response formatting (build spec §5).

The live Perplexity call goes through the pinned SDK; these tests exercise the
retry predicate, the provenance formatting, and the node's fail-loud behavior
with the SDK call stubbed (unit-level double — the live use-case run hits the
real API).
"""

import importlib

import httpx
import perplexity as pplx
import pytest

# `specforge.nodes.deep_research` attribute is shadowed by the re-exported
# function in nodes/__init__; fetch the real module via importlib.
dr = importlib.import_module("specforge.nodes.deep_research")
from specforge.nodes.deep_research import (
    PPLX_RETRY,
    PPLX_TIMEOUT,
    _format_research_context,
    _pplx_retry_on,
)


def _http_status(code):
    req = httpx.Request("GET", "https://api.perplexity.ai/x")
    return httpx.HTTPStatusError("err", request=req, response=httpx.Response(code, request=req))


def test_retry_on_transient_httpx():
    assert _pplx_retry_on(httpx.ConnectError("x")) is True
    assert _pplx_retry_on(httpx.ReadTimeout("x")) is True


def test_retry_on_http_status_codes():
    assert _pplx_retry_on(_http_status(429)) is True
    assert _pplx_retry_on(_http_status(503)) is True
    assert _pplx_retry_on(_http_status(404)) is False
    assert _pplx_retry_on(_http_status(400)) is False


def test_retry_on_perplexity_sdk_types():
    err = pplx.AuthenticationError.__new__(pplx.AuthenticationError)  # 401 → no retry
    err.status_code = 401
    assert _pplx_retry_on(err) is False


def test_retry_on_non_retryable_falls_through_to_default():
    assert _pplx_retry_on(ValueError("bad")) is False


def test_retry_policy_fail_fast():
    assert PPLX_RETRY.max_attempts == 2  # 1 try + 1 retry
    assert PPLX_TIMEOUT.run_timeout == 600.0


def test_format_research_context_includes_sources():
    txt = _format_research_context("body", ["https://x.example", "https://y.example"], [])
    assert "body" in txt
    assert "Sources:" in txt and "[1] https://x.example" in txt and "[2] https://y.example" in txt


def test_format_research_context_handles_citation_objects():
    class C:  # SDK citation-like object
        def __init__(self, url):
            self.url = url

    txt = _format_research_context("ans", [C("https://z.example")], [])
    assert "[1] https://z.example" in txt


async def test_node_formats_research_context(monkeypatch):
    async def fake(query, runtime=None):
        return {"answer": "RESEARCH BODY", "citations": ["https://a.example"], "search_results": []}

    monkeypatch.setattr(dr, "_call_perplexity", fake)
    out = await dr.deep_research({"research_query": "q"}, None)
    assert out["research_context"].startswith("RESEARCH BODY")
    assert "Sources:" in out["research_context"]


async def test_node_empty_answer_fails_loud(monkeypatch):
    async def fake(query, runtime=None):
        return {"answer": "   ", "citations": [], "search_results": []}

    monkeypatch.setattr(dr, "_call_perplexity", fake)
    with pytest.raises(RuntimeError, match="empty content"):
        await dr.deep_research({"research_query": "q"}, None)
