"""`deep_research` — plain async node calling Perplexity directly (build spec §5, I6/I7).

Uses the pinned `perplexityai` SDK **async job API** (submit-and-poll), which is
what the spec's §5 design wanted — the spec's `/v1/async/sonar` endpoint was
wrong (the §5/§13 OPEN "confirm the live schema" item). The real surface:

  * submit: `client.async_.chat.completions.create(request={model, messages, ...})`
    → a job with `.id` / `.status` / `.response`;
  * poll:   `client.async_.chat.completions.get(api_request=id)` until `.response`
    is populated (a `StreamChunk` with `.choices[0].message.content`,
    `.citations`, `.search_results`).

Submit-and-poll (vs one long blocking completion) is required because a
high-effort deep-research job runs several minutes and a single held connection
read-times-out; short polls decouple the connection from the server-side job and
keep `idle_timeout`/`heartbeat` meaningful.

NO `@tool`, NO fixture, NO `error_handler`, NO degraded mode. Fail loud (I7): on
exhausted retries, a terminal FAILED status, or poll exhaustion the node RAISES
and the run HALTS — no canned research is ever substituted. Citations are
provenance only; they NEVER feed the judge (I1).
"""

from __future__ import annotations

import asyncio
from typing import Optional

import httpx
from langgraph.runtime import Runtime
from langgraph.types import RetryPolicy, TimeoutPolicy, default_retry_on
from perplexity import AsyncPerplexity

from .. import config
from ..state import AgentState

try:  # SDK exception types drive the retry predicate.
    import perplexity as pplx
except ImportError:  # pragma: no cover
    pplx = None

_TERMINAL_FAILURE = {"FAILED", "CANCELLED", "CANCELED", "ERROR", "EXPIRED"}


# ── resilience wiring (§5) ─────────────────────────────────────────────
def _pplx_retry_on(exc: BaseException) -> bool:
    """Retry transient failures only. MUST fall through to `default_retry_on`
    or we would REPLACE its exclusion list (§5 🟠).

    The SDK raises `perplexity.*` (openai-style: `RateLimitError`,
    `AuthenticationError`, `BadRequestError` subclass `APIStatusError` with
    `.status_code`; `APITimeoutError` subclasses `APIConnectionError`)."""
    if pplx is not None:
        if isinstance(exc, pplx.APIConnectionError):  # incl. APITimeoutError
            return True
        if isinstance(exc, pplx.APIStatusError):
            code = getattr(exc, "status_code", None)
            if code is None:
                return isinstance(exc, pplx.RateLimitError)
            return code == 429 or code >= 500  # retry 429 + 5xx; never other 4xx (401/400)
    if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout,
                        httpx.WriteTimeout, httpx.PoolTimeout, httpx.RemoteProtocolError)):
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return default_retry_on(exc)  # fall through — keeps the default exclusions


PPLX_TIMEOUT = TimeoutPolicy(
    run_timeout=config.PPLX_RUN_TIMEOUT,  # hard cap on the whole node
    idle_timeout=config.PPLX_IDLE_TIMEOUT,  # each poll heartbeats, so this catches a stalled node
    refresh_on="auto",
)

PPLX_RETRY = RetryPolicy(
    initial_interval=config.PPLX_RETRY_INITIAL_INTERVAL,
    backoff_factor=config.PPLX_RETRY_BACKOFF_FACTOR,
    max_interval=config.PPLX_RETRY_MAX_INTERVAL,
    max_attempts=config.PPLX_RETRY_MAX_ATTEMPTS,  # 2 = 1 try + 1 retry (fail fast)
    jitter=True,
    retry_on=_pplx_retry_on,
)


# ── response formatting ────────────────────────────────────────────────
def _citation_url(c) -> str:
    return c if isinstance(c, str) else (getattr(c, "url", None) or str(c))


def _format_research_context(answer: str, citations: list, search_results: list) -> str:
    """Answer + a provenance appendix (human spot-check only; never seen by judge)."""
    parts = [(answer or "").strip()]
    if citations:
        lines = [f"[{i + 1}] {_citation_url(u)}" for i, u in enumerate(citations)]
        parts.append("---\nSources:\n" + "\n".join(lines))
    return "\n\n".join(p for p in parts if p)


def _extract(response) -> Optional[dict]:
    """Pull answer + provenance out of a completed job's `.response` StreamChunk."""
    choices = getattr(response, "choices", None)
    if not choices:
        return None
    return {
        "answer": choices[0].message.content,  # NOTE the [0] — choices is an array
        "citations": list(getattr(response, "citations", None) or []),
        "search_results": list(getattr(response, "search_results", None) or []),
    }


async def _submit_job(client: AsyncPerplexity, query: str) -> str:
    job = await client.async_.chat.completions.create(
        request={
            "model": config.PERPLEXITY_MODEL,
            "messages": [{"role": "user", "content": query}],
            "reasoning_effort": config.PERPLEXITY_REASONING_EFFORT,  # {minimal,low,medium,high}
            "search_mode": config.PERPLEXITY_SEARCH_MODE,  # {web,academic,sec}
            "search_recency_filter": config.PERPLEXITY_SEARCH_RECENCY,  # {hour,day,week,month,year}
        }
    )
    if not getattr(job, "id", None):
        raise RuntimeError(f"Perplexity async submit returned no job id: {job!r}")
    return job.id


async def _poll_job(client: AsyncPerplexity, job_id: str, runtime: Optional[Runtime]) -> dict:
    for _ in range(config.MAX_POLL_ATTEMPTS):
        g = await client.async_.chat.completions.get(api_request=job_id)
        if runtime is not None:
            runtime.heartbeat()  # resets idle_timeout; signals progress
        status = (getattr(g, "status", "") or "").upper()
        response = getattr(g, "response", None)
        if response is not None and getattr(response, "choices", None):
            data = _extract(response)
            if data is not None:
                return data
        if status in _TERMINAL_FAILURE:
            raise RuntimeError(
                f"Perplexity job {job_id} ended status={status}: {getattr(g, 'error_message', None)}"
            )
        await asyncio.sleep(config.POLL_INTERVAL_S)
    raise TimeoutError(
        f"Perplexity job {job_id} did not complete within "
        f"{config.MAX_POLL_ATTEMPTS * config.POLL_INTERVAL_S:.0f}s"
    )


async def _call_perplexity(query: str, runtime: Optional[Runtime] = None) -> dict:
    """One LIVE Sonar Deep Research job via the pinned SDK (submit + poll).

    `max_retries=0`: the node's `RetryPolicy` is the single retry layer (§4); the
    SDK's own retry loop is disabled so a failing call doesn't double-retry.
    """
    client = AsyncPerplexity(timeout=config.PERPLEXITY_HTTP_TIMEOUT, max_retries=0)
    job_id = await _submit_job(client, query)
    return await _poll_job(client, job_id, runtime)


async def deep_research(state: AgentState, runtime: Runtime) -> dict:
    """Async node — reads `research_query`, writes `research_context`. Driven by
    `ainvoke`/`astream` (§2). Do NOT wrap in `asyncio.timeout()` — redundant with
    `TimeoutPolicy` and interferes with LangGraph cancellation (§5)."""
    result = await _call_perplexity(state["research_query"], runtime)
    if not (result["answer"] or "").strip():
        raise RuntimeError("Perplexity returned empty content — no research produced (I7)")
    return {
        "research_context": _format_research_context(
            result["answer"], result["citations"], result["search_results"]
        )
    }
