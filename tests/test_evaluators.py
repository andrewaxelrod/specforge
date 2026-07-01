"""Evaluator metric correctness (build spec §9)."""

from eval.evaluators import exact_set_match, precision_recall_f1_summary


def test_exact_set_match_perfect():
    out = {"ungrounded_claim_ids": ["c1", "c3"]}
    ref = {"ungrounded_claim_ids": ["c3", "c1"]}
    res = {d["key"]: d["score"] for d in exact_set_match({}, out, ref)}
    assert res["jaccard_similarity"] == 1.0
    assert res["perfect_set_match"] == 1


def test_exact_set_match_partial():
    out = {"ungrounded_claim_ids": ["c1", "c2"]}
    ref = {"ungrounded_claim_ids": ["c1", "c3"]}
    res = {d["key"]: d["score"] for d in exact_set_match({}, out, ref)}
    assert res["jaccard_similarity"] == 1 / 3  # |∩|=1, |∪|=3
    assert res["perfect_set_match"] == 0


def test_exact_set_match_both_empty():
    res = {d["key"]: d["score"] for d in exact_set_match({}, {"ungrounded_claim_ids": []}, {"ungrounded_claim_ids": []})}
    assert res["jaccard_similarity"] == 1.0
    assert res["perfect_set_match"] == 1


def test_summary_precision_recall_f1():
    # TP=2, FP=1, FN=1 → P=2/3, R=2/3, F1=2/3
    outputs = [{"predicted_flags": [1, 1, 1, 0]}]
    reference = [{"gold_flags": [1, 1, 0, 1]}]
    res = {d["key"]: d["score"] for d in precision_recall_f1_summary(outputs, reference)}
    assert res["precision"] == round(2 / 3, 4)
    assert res["recall"] == round(2 / 3, 4)
    assert res["f1_score"] == round(2 / 3, 4)


def test_summary_perfect_recall():
    outputs = [{"predicted_flags": [1, 0, 1]}]
    reference = [{"gold_flags": [1, 0, 1]}]
    res = {d["key"]: d["score"] for d in precision_recall_f1_summary(outputs, reference)}
    assert res["recall"] == 1.0
    assert res["precision"] == 1.0


def test_summary_length_mismatch_guarded():
    # A misaligned pair must not corrupt counts via silent zip truncation.
    outputs = [{"predicted_flags": [1, 1]}]  # shorter/longer than gold
    reference = [{"gold_flags": [1, 1, 1]}]
    res = {d["key"]: d["score"] for d in precision_recall_f1_summary(outputs, reference)}
    # TP counted over the aligned prefix (2), FN from the dropped gold tail excluded.
    assert res["precision"] == 1.0
