# syntax=docker/dockerfile:1

# ─────────────────────────────────────────────────────────────────────────────
# SpecForge — grounded, human-approved spec generation (LangGraph)
#
# Runtime image for the interactive, human-in-the-loop CLI:
#     python -m specforge.cli --requirement "..."
#
# Python is pinned to 3.12 (project requires >=3.10): every native dependency in
# the stack — faiss-cpu, pydantic-core, numpy, orjson — publishes cp312 manylinux
# wheels for both x86_64 and arm64, so the image builds with no compiler and
# stays slim. (If a future dep ever ships only an sdist, add a builder stage with
# build-essential rather than pulling toolchains into this final image.)
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim

LABEL org.opencontainers.image.title="SpecForge" \
      org.opencontainers.image.description="Turn a one-line business requirement into a grounded, human-approved software spec (LangGraph)."

# Fail loud + stream node-progress live (PYTHONUNBUFFERED), no .pyc clutter,
# quiet/cacheless pip for smaller, reproducible layers.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# ── 1 · dependencies (heavy, cached layer) ───────────────────────────────────
# requirements.txt mirrors pyproject's runtime deps. Install it FIRST, on its
# own, so this expensive layer is only rebuilt when the dependency set changes —
# not on every source edit.
COPY requirements.txt ./
RUN pip install -r requirements.txt

# ── 2 · application (thin layer) ─────────────────────────────────────────────
# Copy the repo, then register the package as an *editable* install with no deps
# (already installed above). Editable is REQUIRED, not a convenience: config.py
# derives PROJECT_ROOT as parents[2] of src/specforge/config.py — i.e. /app — and
# the committed FAISS index (index/), the corpus (company_docs/), the outputs dir,
# and the sqlite checkpoint are all resolved relative to it. A normal install
# would relocate the package into site-packages and PROJECT_ROOT would point
# there, where none of that data exists.
#
# Set --build-arg INSTALL_DEV=true to also install the dev extras (pytest) for a
# test/eval-capable image; the default runtime image stays lean.
ARG INSTALL_DEV=false
COPY . .
RUN pip install -e . --no-deps \
    && if [ "$INSTALL_DEV" = "true" ]; then pip install -e '.[dev]'; fi

# ── 3 · non-root runtime user + writable state ───────────────────────────────
# finalize writes outputs/spec.md and the checkpointer writes
# specforge_checkpoints.sqlite, both under /app — so run as a non-root user that
# owns /app. Pre-create outputs/ (gitignored, hence absent from the build
# context) as a clean bind-mount point.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/outputs \
    && chown -R appuser:appuser /app
USER appuser

# Secrets are NEVER baked into the image — pass them at run time with
# `--env-file .env` (ANTHROPIC_API_KEY, PERPLEXITY_API_KEY, VOYAGE_API_KEY,
# LANGSMITH_API_KEY, LANGSMITH_TRACING, LANGSMITH_PROJECT).
#
# The CLI is interactive (approve / reject / edit at the HITL gate), so give it a
# TTY and bind-mount outputs/ to retrieve the finished spec:
#
#   docker build -t specforge .
#   docker run --rm -it --env-file .env -v "$PWD/outputs:/app/outputs" \
#     specforge --requirement "Build a CSV bulk-upload endpoint for customer records"
#
# Override the entrypoint for the other project commands (needs INSTALL_DEV=true
# for pytest):
#   docker run --rm -it --env-file .env --entrypoint python specforge -m pytest -q
#   docker run --rm -it --env-file .env --entrypoint python specforge -m eval.run_eval
ENTRYPOINT ["python", "-m", "specforge.cli"]
CMD ["--help"]
