# Resilient LangGraph Nodes: Retry, Timeout & Fixture Fallback
## LangGraph ≥1.2 · Python async · Perplexity Deep Research case

***

## Executive Summary

LangGraph 1.2 (released May 2026) ships three composable fault-tolerance primitives that compose in a fixed, engine-enforced order:[^1][^2]

1. **`RetryPolicy`** — exponential backoff with jitter, per-exception predicate, attempt introspection (available since LangGraph 0.2.24)
2. **`TimeoutPolicy`** — per-node `run_timeout` (hard wall-clock) and `idle_timeout` (progress-resetting); raises `NodeTimeoutError`; **async nodes only**
3. **`error_handler`** — a typed recovery function that runs *after retries are exhausted*; receives `NodeError`; can return a `Command` to reroute the graph

These attach directly to `add_node(...)`, keeping fault-tolerance configuration co-located with the node it protects. The canonical execution lifecycle is:

```
attempt starts → run node → exception?
  → retry_policy matches?  yes → wait + retry (clock resets)
                           no  → error_handler?  yes → handler runs with NodeError
                                                 no  → exception bubbles up
```


The Perplexity Deep Research / `sonar-deep-research` endpoint is the hardest class of node to harden: calls routinely run 60–120 seconds, the RPM limit is 5 at most tiers, and the synchronous HTTP endpoint is prone to mid-run connection drops. The right strategy is **submit-and-poll via the async endpoint** wrapped in a LangGraph node that combines a generous `run_timeout`, a minimal `RetryPolicy` (fail-fast on multi-minute calls), a `try/except` timeout gate inside the node body, and a `degraded` flag in graph state so downstream nodes and LangSmith traces always know which mode is active.[^3][^4][^5]

***

## 1. `RetryPolicy` — Current API

Import from `langgraph.types` (the canonical location as of 1.x):[^6][^7]

```python
from langgraph.types import RetryPolicy, default_retry_on
```

> ⚠️ **Older how-to guides** (including the pre-1.0 how-to page still indexed at `langchain-ai.github.io/langgraph/how-tos/node-retries/`) show `from langgraph.pregel import RetryPolicy`. That import still works via re-export but the canonical import path is now `langgraph.types`. Confirm with your installed version.

### Default field values[^8][^6]

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `initial_interval` | `float` | `0.5` | Seconds before first retry |
| `backoff_factor` | `float` | `2.0` | Interval multiplier per attempt |
| `max_interval` | `float` | `128.0` | Max seconds between retries |
| `max_attempts` | `int` | `3` | Total attempts incl. first |
| `jitter` | `bool` | `True` | Adds random jitter (thundering-herd mitigation) |
| `retry_on` | predicate or exception type(s) | `default_retry_on` | See below |

### `retry_on` — what is and isn't retried by default[^7][^1]

`default_retry_on` retries **all** exceptions *except*:

- `ValueError`, `TypeError`, `ArithmeticError`, `ImportError`, `LookupError`, `NameError`, `SyntaxError`, `RuntimeError`, `ReferenceError`, `StopIteration`, `StopAsyncIteration`, `OSError`
- For `requests`/`httpx` exceptions, only 5xx status codes are retried (not 4xx)

`NodeTimeoutError` does **not** inherit from the built-in `TimeoutError` (which is a subclass of `OSError`) — this is by design so the default retry predicate treats it as retryable.[^9]

### Custom `retry_on` — extending, not replacing, defaults[^1]

```python
from langgraph.types import RetryPolicy, default_retry_on
import perplexity

def perplexity_retry_on(exc: BaseException) -> bool:
    # Retry Perplexity 5xx and connection errors; bail on 4xx (bad query, auth)
    if isinstance(exc, perplexity.RateLimitError):
        return True                    # 429 — worth a retry after backoff
    if isinstance(exc, perplexity.APIConnectionError):
        return True                    # network blip
    if isinstance(exc, perplexity.APIStatusError):
        return exc.status_code >= 500  # 5xx only
    if isinstance(exc, perplexity.AuthenticationError):
        return False                   # misconfiguration, not transient
    return default_retry_on(exc)       # fall through to LangGraph defaults
```

### Retry tradeoff — multi-minute calls

> ⚠️ **Critical design decision**: retrying a 3-minute Perplexity Deep Research call with 3 attempts and exponential backoff can consume 12+ minutes of wall-clock time before the graph falls back. For a long-running external call, a **small `max_attempts` (2) combined with a tight `run_timeout`** is usually better than generous retries. Reserve retry budget for fast, transient failures; use the `error_handler` for the "give up and serve cached fixture" path.

### Inspecting attempt number inside a node[^10][^1]

```python
from langgraph.runtime import Runtime

async def my_node(state: AgentState, runtime: Runtime) -> dict:
    attempt = runtime.execution_info.node_attempt  # 1-indexed
    if attempt > 1:
        # Switch to lighter-weight fallback on retry
        ...
```

`Runtime` is injected automatically by parameter name (`runtime: Runtime`). `ExecutionInfo` fields: `node_attempt`, `node_first_attempt_time`, `thread_id`, `run_id`, `checkpoint_id`, `task_id`.[^11][^10]

***

## 2. `TimeoutPolicy` — Current API (requires `langgraph>=1.2`)

```python
from langgraph.types import TimeoutPolicy
```


### Constructor signature[^12]

```python
TimeoutPolicy(
    *,
    run_timeout: float | timedelta | None = None,
    idle_timeout: float | timedelta | None = None,
    refresh_on: Literal["auto", "heartbeat"] = "auto",
)
```

### `run_timeout` vs `idle_timeout`[^2][^13][^1]

| | `run_timeout` | `idle_timeout` |
|---|---|---|
| Clock resets on progress? | **Never** — hard wall-clock | **Yes** — resets on any progress signal |
| Best for | Hard SLA cap on total node time | Detecting truly stalled / hung calls |
| When it fires | N seconds after attempt start | N seconds after last progress signal |
| Use for Perplexity Deep Research | ✅ Primary cap | ✅ Detect hung polling loops |

**Progress signals** under `refresh_on="auto"`: state channel writes, stream chunks, child-task scheduling, `runtime.heartbeat()` calls, any LangChain callback event from the node or its descendants.[^1]

> ⚠️ **Async-only hard constraint**: `TimeoutPolicy` relies on `asyncio` task cancellation. Sync nodes with a `timeout=` parameter are rejected at `compile()` time. To wrap blocking I/O, use `asyncio.to_thread()` inside an `async def` node.[^12][^1]

### `NodeTimeoutError` attributes[^9][^1]

| Attribute | Type | Description |
|---|---|---|
| `node` | `str` | Name of the timed-out node |
| `elapsed` | `float` | Seconds elapsed before timeout fired |
| `kind` | `"idle"` or `"run"` | Which limit fired |
| `idle_timeout` | `float \| None` | Configured idle timeout |
| `run_timeout` | `float \| None` | Configured run timeout |

When a timeout fires, LangGraph cancels the attempt, **clears any partial writes** from that attempt, and lets the retry policy decide whether to retry. This prevents zombie state in checkpoints.[^14][^13][^1]

### Manual heartbeats for polling loops[^1]

For a Perplexity submit-and-poll pattern, each successful poll response is a natural progress signal under `refresh_on="auto"`. To be explicit (or to narrow what counts as progress):

```python
async def research_node(state: AgentState, runtime: Runtime) -> dict:
    request_id = await submit_perplexity_job(state["query"])
    while True:
        result = await poll_perplexity(request_id)
        runtime.heartbeat()             # resets idle_timeout clock explicitly
        if result["status"] == "COMPLETED":
            return {"research_result": result["output"]}
        await asyncio.sleep(10)
```

***

## 3. `error_handler` — Current API (requires `langgraph>=1.2`)

The handler fires **only after all retry attempts are exhausted**. It is injected with a typed `NodeError` parameter (the same parameter-injection pattern as `Runtime`):[^2][^1]

```python
from langgraph.errors import NodeError
from langgraph.types import Command

def on_research_failed(state: AgentState, error: NodeError) -> Command:
    # error.node  — name of the failed node
    # error.error — the underlying exception
    return Command(
        update={"degraded": True, "degraded_reason": str(error.error)},
        goto="next_node",  # or END
    )
```

### Key behavioral guarantees[^2][^1]

- **Atomic transition**: when the original node fails, its `ERROR` write is committed to the checkpoint, and the handler is scheduled as a new task in the same superstep. If the process crashes mid-handler, the next run **re-schedules the handler**, not the failed original node.
- **One handler per node**: you cannot nest error handlers.
- **Handler failures bubble up**: if the handler itself raises, the exception propagates with no further safety net — keep handler logic simple and reliable.
- `interrupt()` raised inside a node bypasses both retry and error handler (it uses LangGraph's `GraphBubbleUp` mechanism).[^1]

### `set_node_defaults` — DRY graph-wide defaults[^15][^1]

```python
from langgraph.types import RetryPolicy, TimeoutPolicy
from langgraph.errors import NodeError

graph = (
    StateGraph(AgentState)
    .set_node_defaults(
        retry_policy=RetryPolicy(max_attempts=2),
        timeout=TimeoutPolicy(run_timeout=30),
        error_handler=default_catch_all,
    )
    .add_node("fast_node", fast_node)                          # uses defaults
    .add_node("research", research_node, timeout=TimeoutPolicy(
        run_timeout=300, idle_timeout=60,                      # overrides default
    ))
    .compile()
)
```

Per-node values always override defaults; defaults are resolved at `compile()` time.[^15]

***

## 4. State-Level `degraded` Flag — Signaling Downstream Nodes and LangSmith

### TypedDict state schema

```python
from typing_extensions import TypedDict, Literal
from typing import Optional

class AgentState(TypedDict, total=False):
    query: str
    research_result: Optional[str]
    research_source: Literal["live", "fixture"]   # provenance
    degraded: bool                                 # True when fixture served
    degraded_reason: Optional[str]                 # exception string for observability
    # ... other fields
```

### Propagating degraded mode to LangSmith traces[^16][^17][^18]

LangSmith picks up `metadata` and `tags` from the `RunnableConfig`. The cleanest pattern is to patch the config inside the `error_handler` (which already has access to `RunnableConfig` as an optional third parameter):[^1]

```python
from langchain_core.runnables import RunnableConfig
import langsmith as ls

def on_research_failed(
    state: AgentState,
    error: NodeError,
    config: RunnableConfig,
) -> Command:
    # Dynamically update the LangSmith run's metadata
    rt = ls.get_current_run_tree()
    if rt:
        rt.metadata["degraded_mode"] = True
        rt.metadata["degraded_reason"] = str(error.error)
        rt.tags.extend(["degraded", "fixture-fallback"])

    return Command(
        update={
            "degraded": True,
            "degraded_reason": str(error.error),
            "research_result": load_fixture(),
            "research_source": "fixture",
        },
        goto="synthesize",  # or wherever downstream processing lives
    )
```

Downstream nodes can gate expensive work on `state.get("degraded", False)` and emit their own trace annotations the same way.[^16]

***

## 5. Idempotency and Partial-Failure Considerations

LangGraph retries the **entire node function** on each attempt — there is no partial-replay within a node. For an external call that may have **already committed a side effect** (e.g., Perplexity accepted the job and is running it), a naive retry will fire a second billable request.[^1]

### Pattern: idempotency key in state

```python
import hashlib, uuid

async def research_node(state: AgentState, runtime: Runtime) -> dict:
    # Generate a deterministic idempotency key tied to query + first-attempt timestamp
    first_ts = runtime.execution_info.node_first_attempt_time or 0.0
    idem_key = hashlib.sha256(
        f"{state['query']}:{first_ts:.0f}".encode()
    ).hexdigest()[:16]

    if runtime.execution_info.node_attempt > 1:
        # On retry: check if the first attempt's job is still running before re-submitting
        cached_request_id = state.get("_perplexity_request_id")
        if cached_request_id:
            result = await poll_perplexity(cached_request_id)
            if result["status"] == "COMPLETED":
                return {"research_result": result["output"], "research_source": "live"}
            # still running — poll will re-enter wait loop below
        # else fall through to re-submit (first submit must have failed before returning)

    request_id = await submit_perplexity_job(state["query"])
    # Store request_id in state so retries can find it
    # Note: partial writes are cleared on timeout, so this only persists on success
    return await poll_until_done(request_id, runtime)
```

> ⚠️ **Partial write clearing**: LangGraph clears writes from a timed-out attempt before the next retry. This means `_perplexity_request_id` written mid-node will **not** persist to the checkpoint if the node times out. If you need the request ID to survive a timeout, you must commit it via a separate upstream node or a side-channel store (e.g., `runtime.store`). This is the key idempotency gap in pure LangGraph retry logic.[^1]

### Perplexity async endpoint — the right architecture for multi-minute calls[^3]

Because `sonar-deep-research` synchronous calls can time out mid-run at the HTTP layer, the recommended approach is to use the **async submit-and-poll** pattern:

1. `POST /v1/async/sonar` → returns `request_id` immediately
2. Poll `GET /v1/async/sonar/{request_id}` until `status == "COMPLETED"`

The `GET` polling endpoint has a much higher rate limit (6000 RPM) vs. the 5 RPM submit limit. This decouples the HTTP connection lifetime from the job duration.[^5][^3]

***

## 6. Complete Code Template

The following template wires together all the patterns above. It is written for `langgraph>=1.2`, Python 3.11+, `langchain-anthropic`, `langsmith`, and `perplexityai`.

```python
"""
resilient_research_node.py
LangGraph ≥1.2 — Resilient Perplexity Deep Research node with:
  - RetryPolicy (fail-fast, 2 attempts, custom predicate)
  - TimeoutPolicy (300s run + 60s idle)
  - error_handler → fixture fallback + degraded state flag
  - LangSmith trace annotation
  - Idempotency-aware retry via state
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Literal, Optional

import httpx
import langsmith as ls
from langchain_core.runnables import RunnableConfig
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, RetryPolicy, TimeoutPolicy
from typing_extensions import TypedDict

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

class AgentState(TypedDict, total=False):
    query: str
    research_result: Optional[str]
    research_source: Literal["live", "fixture"]
    degraded: bool
    degraded_reason: Optional[str]
    # Internal: survives only if submit() succeeds before timeout
    _perplexity_request_id: Optional[str]


# ---------------------------------------------------------------------------
# Fixture loader — the "cached fixture" referred to in the brief
# ---------------------------------------------------------------------------

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "deep_research_fixture.json"

def load_fixture(query: str = "") -> str:
    """Return cached fixture content. Extend to key by query hash if needed."""
    if FIXTURE_PATH.exists():
        data = json.loads(FIXTURE_PATH.read_text())
        return data.get("output", "[FIXTURE] No cached content available.")
    return f"[FIXTURE] Cached result for: {query[:80]}"


# ---------------------------------------------------------------------------
# Perplexity submit-and-poll helpers
# (uses async endpoint to decouple HTTP connection from job duration)
# ---------------------------------------------------------------------------

PERPLEXITY_API_KEY = os.environ["PERPLEXITY_API_KEY"]
HEADERS = {
    "Authorization": f"Bearer {PERPLEXITY_API_KEY}",
    "Content-Type": "application/json",
}
SUBMIT_URL = "https://api.perplexity.ai/v1/async/sonar"
POLL_URL   = "https://api.perplexity.ai/v1/async/sonar/{request_id}"
POLL_INTERVAL_S = 10
MAX_POLL_ATTEMPTS = 30  # 30 × 10s = 5 min max poll time


async def submit_perplexity_job(query: str) -> str:
    """Submit deep-research job; return request_id. Raises on HTTP error."""
    payload = {
        "model": "sonar-deep-research",
        "messages": [{"role": "user", "content": query}],
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(SUBMIT_URL, headers=HEADERS, json=payload)
        resp.raise_for_status()
        return resp.json()["request_id"]


async def poll_perplexity(
    request_id: str,
    runtime: Runtime,
    poll_interval: float = POLL_INTERVAL_S,
    max_polls: int = MAX_POLL_ATTEMPTS,
) -> str:
    """Poll until COMPLETED. Calls runtime.heartbeat() each iteration
    to reset the idle_timeout clock. Raises TimeoutError if max polls exceeded."""
    url = POLL_URL.format(request_id=request_id)
    async with httpx.AsyncClient(timeout=15.0) as client:
        for i in range(max_polls):
            resp = await client.get(url, headers=HEADERS)
            resp.raise_for_status()
            data = resp.json()
            runtime.heartbeat()  # reset idle clock — we're making progress
            status = data.get("status")
            if status == "COMPLETED":
                return data["choices"]["message"]["content"]
            if status in ("FAILED", "CANCELLED"):
                raise RuntimeError(f"Perplexity job {request_id} ended with status={status}")
            await asyncio.sleep(poll_interval)
    raise TimeoutError(f"Perplexity job {request_id} did not complete in {max_polls * poll_interval}s")


# ---------------------------------------------------------------------------
# RetryPolicy — fail-fast for multi-minute calls
# ---------------------------------------------------------------------------

import perplexity as pplx

def _perplexity_retry_on(exc: BaseException) -> bool:
    from langgraph.types import default_retry_on
    if isinstance(exc, pplx.RateLimitError):
        return True                    # 429 — back off and retry
    if isinstance(exc, pplx.APIConnectionError):
        return True                    # transient network
    if isinstance(exc, pplx.APIStatusError):
        return exc.status_code >= 500  # 5xx only, not 4xx
    if isinstance(exc, (pplx.AuthenticationError, pplx.ValidationError)):
        return False                   # programming/config errors
    return default_retry_on(exc)

RESEARCH_RETRY_POLICY = RetryPolicy(
    initial_interval=5.0,      # Perplexity needs breathing room after a 429
    backoff_factor=2.0,
    max_interval=60.0,
    max_attempts=2,            # ⚡ FAIL FAST: 1 attempt + 1 retry max
    jitter=True,
    retry_on=_perplexity_retry_on,
)

# ---------------------------------------------------------------------------
# TimeoutPolicy — generous run cap + idle watchdog
# ---------------------------------------------------------------------------

RESEARCH_TIMEOUT = TimeoutPolicy(
    run_timeout=300.0,    # 5 min hard cap; Deep Research averages 60–120s
    idle_timeout=60.0,    # abort if no poll heartbeat for 60s
    refresh_on="auto",    # reset on heartbeat() + any LangChain callback
)


# ---------------------------------------------------------------------------
# Core node — async (required for TimeoutPolicy)
# ---------------------------------------------------------------------------

async def perplexity_research_node(
    state: AgentState,
    runtime: Runtime,
) -> dict[str, Any]:
    """
    Attempt live Perplexity Deep Research call.
    Returns dict to merge into AgentState on success.
    On exception: re-raise so RetryPolicy / error_handler can take over.
    """
    query = state["query"]
    attempt = runtime.execution_info.node_attempt  # 1-indexed

    # ── Idempotency: on retry, check if the previous submit is still running ──
    if attempt > 1 and (existing_id := state.get("_perplexity_request_id")):
        logger.info("Retry %d: checking in-flight job %s", attempt, existing_id)
        try:
            result = await poll_perplexity(existing_id, runtime)
            return {
                "research_result": result,
                "research_source": "live",
                "degraded": False,
            }
        except Exception:
            pass  # job failed/cancelled — fall through to fresh submit

    # ── Submit new job ──
    logger.info("Submitting Perplexity deep-research job (attempt %d)", attempt)
    request_id = await submit_perplexity_job(query)
    # NOTE: This write is speculative; if we time out before returning,
    # LangGraph will clear it.  See idempotency discussion in README.

    # ── Poll until done ──
    result = await poll_perplexity(request_id, runtime)
    return {
        "research_result": result,
        "research_source": "live",
        "_perplexity_request_id": request_id,
        "degraded": False,
    }


# ---------------------------------------------------------------------------
# Error handler — fires after all retries are exhausted
# ---------------------------------------------------------------------------

def on_research_exhausted(
    state: AgentState,
    error: NodeError,
    config: RunnableConfig,
) -> Command:
    """
    Fallback to cached fixture and mark graph state as degraded.
    Also annotates the LangSmith trace.
    """
    reason = f"{type(error.error).__name__}: {error.error}"
    logger.warning("research node failed after retries: %s — serving fixture", reason)

    # ── Annotate LangSmith trace dynamically ──
    run_tree = ls.get_current_run_tree()
    if run_tree:
        run_tree.metadata.update({
            "degraded_mode": True,
            "degraded_reason": reason,
            "failed_node": error.node,
        })
        run_tree.tags.extend(["degraded", "fixture-fallback"])

    return Command(
        update={
            "research_result": load_fixture(state.get("query", "")),
            "research_source": "fixture",
            "degraded": True,
            "degraded_reason": reason,
        },
        goto="synthesize",  # skip any live-only enrichment nodes
    )


# ---------------------------------------------------------------------------
# Downstream nodes — gate on degraded flag
# ---------------------------------------------------------------------------

async def synthesize_node(state: AgentState) -> dict[str, Any]:
    """Produce final answer. Adapts behaviour when in degraded mode."""
    if state.get("degraded"):
        disclaimer = "\n\n⚠️ *Research data served from cached fixture — live API unavailable.*"
        return {"final_answer": (state.get("research_result", "") + disclaimer)}
    # ... normal synthesis logic ...
    return {"final_answer": state.get("research_result", "")}


# ---------------------------------------------------------------------------
# Graph assembly
# ---------------------------------------------------------------------------

builder = StateGraph(AgentState)

builder.add_node(
    "research",
    perplexity_research_node,
    retry_policy=RESEARCH_RETRY_POLICY,
    timeout=RESEARCH_TIMEOUT,
    error_handler=on_research_exhausted,
)
builder.add_node("synthesize", synthesize_node)

builder.add_edge(START, "research")
builder.add_edge("research", "synthesize")
builder.add_edge("synthesize", END)

graph = builder.compile()
```

***

## 7. Patterns, Tradeoffs, and Flags

### Retry vs. Fail-Fast for Long-Running Calls

The `default_retry_on` predicate and `max_attempts=3` defaults work well for fast nodes (< 5 s). For Perplexity Deep Research, they compound badly:[^19]

| Scenario | Wall-clock cost |
|---|---|
| 3 attempts × 120s call + backoff | ~400–450 seconds before fallback |
| 2 attempts × 120s call + 5s backoff | ~250 seconds before fallback |
| 1 attempt + immediate fallback (`max_attempts=1`) | ~120s + fixture latency |

Recommended: `max_attempts=2`, `initial_interval=5.0`. This gives one retry for genuine transient network failures without compounding a stuck job. Use `runtime.execution_info.node_attempt` inside the node to detect the retry and check for an in-flight job before re-submitting.[^1]

### `run_timeout` Sizing

The Perplexity community reports Deep Research taking 60–120 seconds typically, with some jobs timing out even after extensive polling. A `run_timeout=300` (5 minutes) provides a safe margin while bounding maximum graph latency. Pair with `idle_timeout=60` to catch hung polling loops (e.g., a poll that never returns due to connection issues).[^19]

### Internal `asyncio.timeout` vs. `TimeoutPolicy`

With `TimeoutPolicy` from LangGraph 1.2, there is **no need** to wrap the Perplexity call in a manual `asyncio.timeout()` block — LangGraph handles cancellation and partial-write clearing automatically. Adding a redundant `asyncio.timeout()` inside the node would interfere with LangGraph's cancellation machinery. However, you may use `asyncio.timeout()` inside helper functions (like `submit_perplexity_job`) to cap individual HTTP round-trips independently of the node-level timeout.[^14][^1]

### `try/except` Inside the Node vs. `error_handler`

| Pattern | When to use |
|---|---|
| `try/except` inside node body | Handle expected non-retryable conditions inline (e.g., empty result from a valid API call) |
| `RetryPolicy` | Transient, automatically-retryable failures (5xx, network reset) |
| `error_handler` | Post-retry compensation: set `degraded` flag, load fixture, re-route graph |

Do not use `try/except` inside the node to swallow exceptions that should trigger the retry policy — catch-and-silence defeats `RetryPolicy` entirely.

### Version-Specific API Notes

| API | Minimum version | Status |
|---|---|---|
| `RetryPolicy` | `langgraph>=0.2.24` | Stable[^6] |
| `TimeoutPolicy`, `NodeTimeoutError` | `langgraph>=1.2` | Stable[^1][^12][^9] |
| `error_handler=` on `add_node` | `langgraph>=1.2` | Stable[^1][^2] |
| `set_node_defaults()` | `langgraph>=1.2` | Stable[^15] |
| `runtime.execution_info.node_attempt` | `langgraph>=1.2` | Stable[^10][^20] |
| `DeltaChannel` (checkpoint optimization) | `langgraph>=1.2` | **Beta** — API may change[^21] |
| `RunControl` / `request_drain()` | `langgraph>=1.2` | Stable[^1] |
| Perplexity `AsyncPerplexity` client | `perplexityai` current | Stable[^22] |
| Perplexity async endpoint (`/v1/async/sonar`) | Perplexity API current | Community-recommended for long jobs[^3] |

### LangSmith Trace Annotation — Two Approaches

1. **Via `error_handler`** (shown above): call `ls.get_current_run_tree()` and mutate `.metadata` / `.tags` — this labels the trace at the point of failure.[^16]
2. **Via `config` metadata at invocation time**: pass `config={"metadata": {"env": "prod"}, "tags": ["v2"]}` to `graph.ainvoke(...)` — these are set before execution and survive regardless of degraded/live mode.[^18]

For the degraded flag specifically, approach 1 is preferred because the flag value isn't known until run time.

***

## 8. Execution Order Summary

```
graph.ainvoke({"query": "..."}, config={...})
  │
  └─► research node (attempt 1)
        ├── TimeoutPolicy: run_timeout=300s, idle_timeout=60s
        ├── submit_perplexity_job()  ← async, HTTP timeout=30s
        └── poll_perplexity()        ← runtime.heartbeat() each poll
              │
              ├── success → return {"research_result": ..., "degraded": False}
              │                     └─► synthesize node
              │
              └── exception (5xx / timeout)
                    └─► RetryPolicy: attempt 2
                          ├── check in-flight job ID from state
                          │     ├── COMPLETED → return live result
                          │     └── failed/missing → re-submit
                          │
                          └── exception again → error_handler fires
                                ├── load_fixture()
                                ├── annotate LangSmith trace
                                └── Command(update={"degraded": True, ...}, goto="synthesize")
                                            └─► synthesize node (reads degraded flag)
```

---

## References

1. [Fault tolerance - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/fault-tolerance) - Timeouts are async-only: sync nodes with a timeout are rejected at compile time. One handler per nod...

2. [Fault Tolerance in LangGraph: Retries, Timeouts and Error ...](https://www.langchain.com/blog/fault-tolerance-in-langgraph) - Production agents fail in ways prototypes never do. This post walks through the three fault toleranc...

3. [sonar-deep-research⁠ requests randomly stopping mid-run](https://community.perplexity.ai/t/sonar-deep-research-requests-randomly-stopping-mid-run/4266) - Has anyone seen sonar-deep-research requests randomly stopping mid-run? For example, incomplete resp...

4. [async_deep_research - Perplexity MCP Server - PolicyLayer](https://policylayer.com/tools/family-it-guy-perplexity-mcp/async-deep-research) - async_deep_research: Submit a long-running deep research query asynchronously. Use this… High-risk E...

5. [Rate Limits & Usage Tiers - Perplexityperplexity.mintlify.app › guides › rate-limits-usage-tiers](https://perplexity.mintlify.app/guides/rate-limits-usage-tiers)

6. [RetryPolicy | langgraph](https://reference.langchain.com/python/langgraph/types/RetryPolicy)

7. [How to add node retry policies¶](https://langchain-ai.github.io/langgraph/how-tos/node-retries/) - Build reliable, stateful AI systems, without giving up control

8. [1.0.3 • pypi-langgraph • tessl • Registry](https://tessl.io/registry/tessl/pypi-langgraph/files/docs/retry-caching.md) - Building stateful, multi-actor applications with LLMs

9. [NodeTimeoutError | langgraph - LangChain Reference Docs](https://reference.langchain.com/python/langgraph/errors/NodeTimeoutError) - Python API reference for errors.NodeTimeoutError in langgraph. Part of the LangChain ecosystem.

10. [ExecutionInfo | langgraph - LangChain Reference](https://reference.langchain.com/python/langgraph/runtime/ExecutionInfo) - Python API reference for runtime.ExecutionInfo in langgraph. Part of the LangChain ecosystem.

11. [Runtime | langgraph - LangChain Reference](https://reference.langchain.com/python/langgraph/runtime/Runtime) - This class is injected into graph nodes and middleware. It provides access to context , store , stre...

12. [TimeoutPolicy | langgraph - LangChain Reference](https://reference.langchain.com/python/langgraph/types/TimeoutPolicy) - Timeouts rely on asyncio cancellation. If your node uses synchronous time.sleep() or other CPU-bound...

13. [Deep Dive into LangGraph 1.2: Advanced Fault Tolerance and ...](https://explore.n1n.ai/blog/langgraph-1-2-deep-dive-fault-tolerance-streaming-2026-06-01) - Explore the new features of LangGraph 1.2.0, including node-level timeouts, error handlers, graceful...

14. [timeout | langgraph - LangChain Reference Docs](https://reference.langchain.com/python/langgraph/pregel/_read/PregelNode/timeout)

15. [set_node_defaults | langgraph - LangChain Reference Docs](https://reference.langchain.com/python/langgraph/graph/state/StateGraph/set_node_defaults)

16. [Add metadata and tags to traces - Docs by LangChain](https://docs.langchain.com/langsmith/add-metadata-tags)

17. [traceable — 🦜️🛠️ LangSmith documentation](https://docs.smith.langchain.com/reference/python/run_helpers/langsmith.run_helpers.traceable)

18. [LangSmith Observability - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/observability)

19. [Sonar-deep-research taking longer than expected - #2 by ashhh_3](https://community.perplexity.ai/t/sonar-deep-research-taking-longer-than-expected/3599/2) - During this time, my system keeps polling the endpoint 70–80 times before it finally returns COMPLET...

20. [Use the graph API - Docs by LangChain](https://docs.langchain.com/oss/python/langgraph/use-graph-api) - Access execution info inside a node. You can access execution identity and retry information via run...

21. [LangGraph 1.2: Per-Node Timeouts, DeltaChannel, and Streaming v3](https://byteiota.com/langgraph-1-2-per-node-timeouts-deltachannel-and-streaming-v3/)

22. [Deep Research Workflows - Perplexity API](https://docs.perplexity.ai/docs/cookbook/articles/async-deep-research/README) - Keep concurrent requests to 3-5 to stay within rate limits and avoid throttling. Check your rate lim...

