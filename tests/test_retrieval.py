"""Retrieval math + threshold behaviour, incl. the no-match signal (build spec §6)."""

import math

from langchain_core.documents import Document

from specforge.config import RELEVANCE_THRESHOLD
from specforge.retrieval.search import (
    GroundingResult,
    cosine_from_normalized_l2,
    format_doc,
    search_standards,
)


def test_cosine_from_normalized_l2_endpoints():
    # Input is the SQUARED L2 distance D = 2(1-cos) that FAISS IndexFlatL2 returns.
    assert cosine_from_normalized_l2(0.0) == 1.0  # D=0   → cos 1 (identical)
    assert cosine_from_normalized_l2(2.0) == 0.0  # D=2   → cos 0 (orthogonal)
    assert math.isclose(cosine_from_normalized_l2(0.6), 0.70, abs_tol=1e-9)  # D=0.6 → cos 0.70
    assert cosine_from_normalized_l2(4.0) == 0.0  # D=4   → cos -1, clamped (not negative)


def test_cosine_monotonic_decreasing():
    assert cosine_from_normalized_l2(0.2) > cosine_from_normalized_l2(0.9)


def test_format_doc_prefixes_id():
    doc = Document(page_content="Body text", metadata={"id": "ACME-SEC-004", "title": "Rate Limiting"})
    s = format_doc(doc)
    assert s.startswith("[ACME-SEC-004]")
    assert "Rate Limiting" in s and "Body text" in s


class _FakeVS:
    """Minimal stand-in for a FAISS vectorstore's relevance-score API."""

    def __init__(self, scored):
        self._scored = scored

    def similarity_search_with_relevance_scores(self, query, k):
        return self._scored[:k]


def _doc(i):
    return Document(page_content=f"[ACME-{i}] std", metadata={"id": f"ACME-{i}"})


def test_search_matches_above_threshold():
    vs = _FakeVS([(_doc(1), 0.91), (_doc(2), 0.80), (_doc(3), 0.10)])
    res = search_standards("q", vs=vs)
    assert res.matched is True
    assert res.signal == "standards_matched"
    assert res.best_score == 0.91
    assert len(res.documents) == 2  # only the two ≥ 0.75


def test_search_no_match_is_first_class_signal():
    vs = _FakeVS([(_doc(1), 0.33), (_doc(2), 0.20)])  # both below RELEVANCE_THRESHOLD
    res = search_standards("q", vs=vs)
    assert res.matched is False
    assert res.signal == "no_standards_matched"
    assert res.documents == []
    assert res.best_score == 0.33  # logged for calibration even on a miss


def test_threshold_boundary_inclusive():
    vs = _FakeVS([(_doc(1), RELEVANCE_THRESHOLD)])
    res = search_standards("q", vs=vs)
    assert res.matched is True  # >= threshold, inclusive


def test_best_score_is_builtin_float_not_numpy():
    # FAISS returns numpy.float32; best_score MUST be a builtin float or the
    # checkpointer's msgpack serde blows up under durability="sync".
    import numpy as np

    vs = _FakeVS([(_doc(1), np.float32(0.91)), (_doc(2), np.float32(0.2))])
    res = search_standards("q", vs=vs)
    assert type(res.best_score) is float  # not numpy.float32
    # And it must survive the checkpointer's serializer (what actually failed live).
    from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

    JsonPlusSerializer().dumps_typed({"best_score": res.best_score, "grounding_matched": res.matched})


def test_real_faiss_squared_l2_relevance_regression():
    """Regression for the squared-L2 relevance bug (§6/§13).

    Uses a REAL FAISS index (the mocked-vectorstore tests above cannot catch a
    wrong distance transform). FAISS IndexFlatL2 returns SQUARED L2, so a doc at
    true cosine 0.70 must score exactly 0.70 — the old `1 - D**2/2` formula scored
    it 0.82, silently inflating relevance and lowering the effective threshold.
    """
    from langchain_community.vectorstores import FAISS
    from langchain_community.vectorstores.utils import DistanceStrategy
    from langchain_core.documents import Document
    from langchain_core.embeddings import Embeddings

    Q = [1.0, 0.0]
    high = [0.80, 0.6]  # cos(Q, high) = 0.80
    low = [0.70, math.sqrt(1 - 0.70 ** 2)]  # cos(Q, low) = 0.70

    class FakeEmb(Embeddings):
        def embed_documents(self, texts):
            return [high if "high" in t else low for t in texts]

        def embed_query(self, text):
            return Q

    docs = [Document(page_content="[ACME-HI] high", metadata={"id": "ACME-HI"}),
            Document(page_content="[ACME-LO] low", metadata={"id": "ACME-LO"})]
    vs = FAISS.from_documents(docs, FakeEmb(),
                              distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE, normalize_L2=True)
    vs.override_relevance_score_fn = cosine_from_normalized_l2  # as load_index does

    res = search_standards("q", vs=vs)
    scores = {d.metadata["id"]: s for d, s in res.documents}
    # Relevance must equal TRUE cosine (the buggy 1-D**2/2 gave 0.92 / 0.82).
    assert math.isclose(scores["ACME-HI"], 0.80, abs_tol=1e-6)
    assert math.isclose(scores["ACME-LO"], 0.70, abs_tol=1e-6)
    assert math.isclose(res.best_score, 0.80, abs_tol=1e-6)
