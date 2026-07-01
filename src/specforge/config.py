"""Central constants — model strings, thresholds, timeouts, paths (build spec §12 T0.2).

Every tunable the nodes depend on lives here so there is exactly one place to
change a model id, a temperature, or a retrieval threshold. Nodes import from
`specforge.config`; they never hard-code these values.
"""

from __future__ import annotations

import os
from pathlib import Path

# ── repo paths ─────────────────────────────────────────────────────────
# config.py lives at src/specforge/config.py → repo root is three parents up.
PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
COMPANY_DOCS_DIR: Path = PROJECT_ROOT / "company_docs"
INDEX_DIR: Path = PROJECT_ROOT / "index"
OUTPUTS_DIR: Path = PROJECT_ROOT / "outputs"
OUTPUT_SPEC_PATH: Path = OUTPUTS_DIR / "spec.md"

# The four standards subdirs are the ONLY corpus. The top-level `_`-prefixed
# meta files (`_DEMO-CLAIMS.md` = eval answer key, `_SOURCES.md` = attribution)
# MUST NOT be embedded — doing so leaks gold labels into `context_docs` and
# silently corrupts both production grounding and the eval (§6 corpus-scope 🔴).
CORPUS_SUBDIRS: tuple[str, ...] = (
    "api-design",
    "engineering",
    "house-standards",
    "security",
)

# ── control flow ───────────────────────────────────────────────────────
MAX_REVISIONS: int = 2  # revise↔judge loop cap; Python owns termination, never recursion_limit (I2)

# ── retrieval / grounding (§6) ─────────────────────────────────────────
# Cosine-equivalent similarity; below ⇒ not a match. CALIBRATED for voyage-3.5
# (§6/§13 OPEN item, resolved at build time against the live embedder + corpus).
# The spec's 0.75 was inherited from the FAISS note's bge-large config; voyage-3.5
# cosines run lower on this corpus — strong convention matches land ~0.58–0.62,
# weaker-but-real ~0.42–0.47, and clear non-matches ~0.33–0.38. 0.40 cleanly
# separates real matches (rate-limit/pagination/auth demos surface their ACME
# standards) from non-matches ("catering vendor" → ABSTAIN). Log best_score to
# LangSmith to re-tune if the corpus or embedder changes.
RELEVANCE_THRESHOLD: float = 0.40
MAX_CANDIDATES: int = 10  # fetch window (NOT a forced top-k — supersedes overview's k=4)
MIN_RESULTS: int = 1  # < MIN_RESULTS above threshold ⇒ no_standards_matched ⇒ judge ABSTAINs

EMBEDDING_MODEL: str = "voyage-3.5"  # Anthropic-recommended; pinned in index_manifest.json
NORMALIZE_EMBEDDINGS: bool = True  # voyage vectors are unit-norm; keep normalize_L2 consistent
INDEX_NAME: str = "index"  # save_local writes index.faiss + index.pkl
INDEX_MANIFEST_NAME: str = "index_manifest.json"
INDEX_VERSION: str = "v1"
DISTANCE_STRATEGY: str = "EUCLIDEAN_DISTANCE"  # IndexFlatL2 + normalize_L2 ⇒ cosine-equivalent

# ── model ids (§4) ─────────────────────────────────────────────────────
GENQ_MODEL: str = "claude-opus-4-8"  # generate_research_query — adaptive thinking on
DRAFT_MODEL: str = "claude-sonnet-4-6"  # draft
JUDGE_MODEL: str = "claude-opus-4-8"  # judge — temp 0, thinking OFF, structured output
REVISE_MODEL: str = "claude-sonnet-4-6"  # revise
PERPLEXITY_MODEL: str = "sonar-deep-research"  # deep_research

# ── model config: temperatures (§4) ────────────────────────────────────
# NOTE: the Opus 4.8 nodes (generate_research_query, judge) set NO temperature —
# Opus 4.8 DEPRECATED the param (any value → hard 400, verified live). Only the
# Sonnet 4.6 nodes (draft, revise) still accept temperature.
DRAFT_TEMPERATURE: float = 0.6
REVISE_TEMPERATURE: float = 0.3  # below draft's 0.6: stay close, change only what's flagged
DEEP_RESEARCH_TEMPERATURE: float = 0.2

# ── model config: max_tokens (§4) ──────────────────────────────────────
GENQ_MAX_TOKENS: int = 2048
DRAFT_MAX_TOKENS: int = 6000
JUDGE_MAX_TOKENS: int = 3000
REVISE_MAX_TOKENS: int = 6000
DEEP_RESEARCH_MAX_TOKENS: int = 5000  # ~5000 (informational; Sonar body doesn't take max_tokens)

# ── generate_research_query thinking surface (§4 correction) ───────────
# Opus 4.7/4.8 REMOVED budget_tokens (hard 400). Adaptive + effort is the post-4.7 surface.
# Requires langchain-anthropic>=1.4.1 for the output_config kwarg.
GENQ_THINKING: dict = {"type": "adaptive"}
GENQ_OUTPUT_CONFIG: dict = {"effort": "high"}

# ── judge structured output (§4) ───────────────────────────────────────
# Spec pinned "json_schema", but live on Opus 4.8 that method routes through a
# client-side JSON text-parser and the model intermittently emits a trailing
# comma (`{...},}`) → OutputParserException on ~15% of calls (the §4/§13 OPEN
# "does json_schema resolve to native structured output" concern, realized).
# "function_calling" (forced tool use; valid with thinking OFF, per the cautions
# note) returns tool-args parsed by the Anthropic API — no text JSON parsing, so
# it is immune to that failure. Verified live: 0 parse failures across the eval.
JUDGE_STRUCTURED_METHOD: str = "function_calling"  # NOT json_mode/json_object (invalid)

# ── deep_research / Perplexity (§5) ────────────────────────────────────
# Called via the perplexityai SDK (`AsyncPerplexity().chat.completions.create`);
# the spec's `/v1/async/sonar` endpoint does not exist — the SDK owns the schema.
PERPLEXITY_REASONING_EFFORT: str = "high"  # {minimal,low,medium,high}; "default" is NOT valid
PERPLEXITY_SEARCH_RECENCY: str = "month"  # {hour,day,week,month,year}
PERPLEXITY_SEARCH_MODE: str = "academic"  # {web(default),academic,sec}; academic for regulatory asks
PERPLEXITY_HTTP_TIMEOUT: float = 60.0  # SDK per-call timeout (submit + each poll GET are quick)

# Submit-and-poll cadence for the async job (§5). Each poll is a fast GET; the
# server runs the multi-minute job. High-effort deep research can run several
# minutes, so the caps are generous.
POLL_INTERVAL_S: float = 10.0
MAX_POLL_ATTEMPTS: int = 60  # 60 × 10s = 10-min poll cap

# TimeoutPolicy / RetryPolicy tunables (§5). Policy objects are built in
# nodes/deep_research.py to keep langgraph imports out of this leaf module.
PPLX_RUN_TIMEOUT: float = 600.0  # 10-min hard cap on the node (high-effort jobs run minutes)
PPLX_IDLE_TIMEOUT: float = 90.0  # each poll heartbeats every ~10s, so this catches a stalled node
PPLX_RETRY_INITIAL_INTERVAL: float = 5.0
PPLX_RETRY_BACKOFF_FACTOR: float = 2.0
PPLX_RETRY_MAX_INTERVAL: float = 60.0
PPLX_RETRY_MAX_ATTEMPTS: int = 2  # 1 try + 1 retry (fail fast; defaults would compound to ~400s)

# ── observability (§8) ─────────────────────────────────────────────────
LANGSMITH_PROJECT: str = os.environ.get("LANGSMITH_PROJECT", "specforge-prod")
AGENT_VERSION: str = __import__("specforge").__version__

# ── durability (§3) ────────────────────────────────────────────────────
DURABILITY_MODE: str = "sync"  # every super-step durable before the next starts; NEVER "exit"
SQLITE_CHECKPOINT_PATH: Path = PROJECT_ROOT / "specforge_checkpoints.sqlite"
