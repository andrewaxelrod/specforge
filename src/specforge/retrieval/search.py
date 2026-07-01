"""FAISS search mechanics + `GroundingResult` (build spec §6).

Two pitfalls this module is built around:

  1. **L2-vs-cosine sign inversion.** LangChain FAISS defaults to `IndexFlatL2`
     and `DistanceStrategy.COSINE` silently no-ops. We normalise embeddings to
     unit L2 (`normalize_L2=True`) so L2 distance is cosine-equivalent, and we
     inject a relevance fn `cosine = max(0, 1 - D/2)` after load, where D is the
     SQUARED L2 distance FAISS's `IndexFlatL2` returns.
  2. **`similarity_score_threshold` retriever double-filters (#21419).** We do
     NOT use that retriever; we call `similarity_search_with_relevance_scores`
     directly and threshold the returned list ourselves.

The "no standards matched" case (`matched=False`) is a first-class output, not
an error: it drives the judge's ABSTAIN so it can tell "nothing governs this"
from "weak match".
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Optional

from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_core.documents import Document

from .. import config
from ..llm import embeddings


@dataclass
class GroundingResult:
    """Outcome of a retrieval — matched docs, or a first-class no-match signal."""

    query: str
    matched: bool
    documents: list[tuple[Document, float]] = field(default_factory=list)
    best_score: Optional[float] = None
    signal: str = "no_standards_matched"  # or "standards_matched"


def cosine_from_normalized_l2(sq_l2: float) -> float:
    """Map a FAISS IndexFlatL2 raw score (SQUARED L2, in [0,4]) → cosine sim in [0,1].

    For unit-normalized vectors ‖a−b‖² = 2(1 − cos), so cos = 1 − D/2 where D is the
    squared L2 distance FAISS returns. Clamped at 0 so an orthogonal/opposite pair
    never yields a negative score.

    (§6/§13 build-time item, RESOLVED: verified against the pinned faiss-cpu that
    `IndexFlatL2` returns SQUARED L2 — a true-cosine-0.70 pair yields raw D=0.60 —
    so the transform is 1 − D/2, NOT 1 − D²/2. The `**2` form silently lowered the
    0.75 grounding threshold to ~0.65 and let weak matches defeat the ABSTAIN path.)
    """
    return max(0.0, 1.0 - sq_l2 / 2.0)


def format_doc(doc: Document) -> str:
    """Render a retrieved standard as a `context_docs` string the judge can cite.

    Prefixes the standard id so `grounded_map` can key claims → standard ids.
    """
    std_id = doc.metadata.get("id") or doc.metadata.get("source", "UNKNOWN")
    title = doc.metadata.get("title", "")
    header = f"[{std_id}]" + (f" {title}" if title else "")
    return f"{header}\n{doc.page_content}".strip()


def _expected_manifest() -> dict:
    """The manifest values the current config expects an index to have been built with."""
    return {
        "embedding_model": config.EMBEDDING_MODEL,
        "normalize_embeddings": config.NORMALIZE_EMBEDDINGS,
        "distance_strategy": config.DISTANCE_STRATEGY,
        "normalize_L2": config.NORMALIZE_EMBEDDINGS,
    }


def _validate_manifest(manifest: dict) -> None:
    """Fail fast on embedding/normalization drift — it fails *silently* at query time otherwise (§6)."""
    expected = _expected_manifest()
    if manifest.get("embedding_model") != expected["embedding_model"]:
        raise ValueError(
            f"Index embedding_model mismatch: manifest={manifest.get('embedding_model')!r} "
            f"expected={expected['embedding_model']!r}. Rebuild the index."
        )
    if manifest.get("normalize_embeddings") != expected["normalize_embeddings"]:
        raise ValueError(
            f"Index normalize_embeddings mismatch: manifest={manifest.get('normalize_embeddings')!r} "
            f"expected={expected['normalize_embeddings']!r}. Rebuild the index."
        )


_VECTORSTORE: Optional[FAISS] = None


def load_index(index_dir=None, *, force_reload: bool = False) -> FAISS:
    """Load the prebuilt FAISS index, validate its manifest, inject the relevance fn.

    Cached process-wide (embedding-model client + index are expensive to build).
    `allow_dangerous_deserialization=True` is required (pickle executes arbitrary
    code) and safe only because this is a trusted, self-built index.
    """
    global _VECTORSTORE
    if _VECTORSTORE is not None and not force_reload:
        return _VECTORSTORE

    index_dir = index_dir or config.INDEX_DIR
    manifest_path = index_dir / config.INDEX_MANIFEST_NAME
    if not manifest_path.exists():
        raise FileNotFoundError(
            f"No index manifest at {manifest_path}. Build the index first:\n"
            f"  python -m specforge.retrieval.build_index"
        )
    with open(manifest_path, encoding="utf-8") as f:
        manifest = json.load(f)
    _validate_manifest(manifest)

    vs = FAISS.load_local(
        str(index_dir),
        embeddings(),
        index_name=config.INDEX_NAME,
        allow_dangerous_deserialization=True,  # trusted self-built index only
        distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE,
        normalize_L2=manifest.get("normalize_L2", True),
    )
    # load_local does NOT accept relevance_score_fn — set it after load (community practice, §6).
    vs.override_relevance_score_fn = cosine_from_normalized_l2
    _VECTORSTORE = vs
    return vs


def search_standards(query: str, vs: Optional[FAISS] = None) -> GroundingResult:
    """Threshold-based retrieval → `GroundingResult` (§6).

    Fetch `MAX_CANDIDATES`, keep those at/above `RELEVANCE_THRESHOLD`. If fewer
    than `MIN_RESULTS` clear the bar, return a first-class no-match signal.
    """
    vs = vs or load_index()
    # [(doc, relevance in [0,1])], descending. Manual threshold — never the
    # similarity_score_threshold retriever (double-filter bug #21419).
    candidates = vs.similarity_search_with_relevance_scores(query, k=config.MAX_CANDIDATES)
    # FAISS returns numpy.float32 scores; cast to a builtin float or the checkpointer's
    # msgpack serde raises `Type is not msgpack serializable: numpy.float32` when
    # `best_score` lands in state under durability="sync".
    best_score = float(candidates[0][1]) if candidates else None

    above = [(doc, score) for doc, score in candidates if score >= config.RELEVANCE_THRESHOLD]

    if len(above) < config.MIN_RESULTS:
        # matched=False is not an error — it makes the judge ABSTAIN (§4) instead
        # of grading against weak matches and flooding `ungrounded`.
        return GroundingResult(
            query=query,
            matched=False,
            documents=[],
            best_score=best_score,
            signal="no_standards_matched",
        )

    return GroundingResult(
        query=query,
        matched=True,
        documents=above,
        best_score=best_score,
        signal="standards_matched",
    )
