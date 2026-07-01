"""LangSmith observability bootstrap + per-run enrichment (build spec §8).

Tracing activates purely from env read at import time (`LANGSMITH_TRACING`,
`LANGSMITH_API_KEY`, `LANGSMITH_PROJECT`) — no code is required to turn it on.
This module adds the code-side global defaults and the per-invocation
`RunnableConfig` (whose `run_id` MUST be a `uuid.UUID`, not a str, or it is
silently dropped).

The I1 firewall is made visible *in the judge node* (see nodes/judge.py), not
here — this module just wires project/tags/metadata.
"""

from __future__ import annotations

import os
import subprocess
import uuid
from functools import lru_cache
from typing import Optional

from . import config


@lru_cache(maxsize=1)
def git_sha() -> str:
    """Short git SHA for trace metadata; 'unknown' outside a repo/CI checkout."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(config.PROJECT_ROOT),
            capture_output=True,
            text=True,
            timeout=5,
        )
        return out.stdout.strip() or "unknown"
    except Exception:  # pragma: no cover - git may be absent
        return "unknown"


def bootstrap(project_name: Optional[str] = None) -> None:
    """Set process-global LangSmith defaults. Call once at startup.

    Uses `ls.configure` (process-global) — NOT for per-run overrides, which must
    use `ls.tracing_context(...)` since `configure()` is unsafe for concurrent
    overrides. No-ops cleanly if tracing is disabled or the SDK is absent.
    """
    if os.environ.get("LANGSMITH_TRACING", "").lower() != "true":
        return
    try:
        import langsmith as ls
    except ImportError:  # pragma: no cover - langsmith optional at runtime
        return

    ls.configure(
        project_name=project_name or config.LANGSMITH_PROJECT,
        tags=["agent:specforge"],
        metadata={
            "git_sha": git_sha(),
            "agent_version": config.AGENT_VERSION,
            "perplexity_model": config.PERPLEXITY_MODEL,
        },
    )


def run_config(requirement: str, *, env: str = "prod") -> dict:
    """Per-invocation `RunnableConfig` (§8).

    `run_id` is a `uuid.UUID` (a str is silently dropped). `run_id`/`run_name`
    apply to the root span; `tags`/`metadata` cascade to every child span.
    """
    return {
        "run_id": uuid.uuid4(),  # MUST be uuid.UUID, not str
        "run_name": "specforge-run",
        "tags": [f"env:{env}", "agent:specforge"],
        "metadata": {
            "git_sha": git_sha(),
            "agent_version": config.AGENT_VERSION,
            "perplexity_model": config.PERPLEXITY_MODEL,
            "requirement": requirement,
        },
    }
