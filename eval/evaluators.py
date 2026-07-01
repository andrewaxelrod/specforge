"""Per-example + summary evaluators for the grounding judge (build spec §9).

Positive class = ungrounded (flagged) claim. The summary evaluator reads the
target's `predicted_flags` (renamed from the note's mislabeled `gold_flags` to
avoid the collision, §2/§9) against the gold `gold_flags` in `reference_outputs`.
"""

from __future__ import annotations


def exact_set_match(inputs: dict, outputs: dict, reference_outputs: dict) -> list[dict]:
    """Set-compare predicted vs gold ungrounded-id sets for one example.

    Emits `jaccard_similarity` and `perfect_set_match` (1 iff the sets are equal).
    """
    predicted = set(outputs.get("ungrounded_claim_ids", []))
    gold = set(reference_outputs.get("ungrounded_claim_ids", []))
    union = predicted | gold
    jaccard = len(predicted & gold) / len(union) if union else 1.0
    return [
        {"key": "jaccard_similarity", "score": jaccard},
        {"key": "perfect_set_match", "score": 1 if predicted == gold else 0},
    ]


def precision_recall_f1_summary(outputs: list[dict], reference_outputs: list[dict]) -> list[dict]:
    """Corpus-level precision / recall / F1 of the flagged-ungrounded positive class.

    Runs once after all examples. Zips predicted vs gold PER CLAIM; a length
    mismatch would silently truncate and corrupt TP/FP/FN, so we guard it (the
    target also asserts equal length, §9).
    """
    tp = fp = fn = 0
    for out, ref in zip(outputs, reference_outputs):
        predicted_flags = out.get("predicted_flags", []) if isinstance(out, dict) else []
        gold_flags = ref.get("gold_flags", []) if isinstance(ref, dict) else []
        if len(predicted_flags) != len(gold_flags):
            # Guard the zip: never silently drop the tail. Skip the misaligned
            # example rather than miscount (should not happen — target asserts).
            n = min(len(predicted_flags), len(gold_flags))
            predicted_flags, gold_flags = predicted_flags[:n], gold_flags[:n]
        for pred, gold in zip(predicted_flags, gold_flags):
            if pred == 1 and gold == 1:
                tp += 1
            elif pred == 1 and gold == 0:
                fp += 1
            elif pred == 0 and gold == 1:
                fn += 1

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return [
        {"key": "precision", "score": round(precision, 4)},
        {"key": "recall", "score": round(recall, 4)},
        {"key": "f1_score", "score": round(f1, 4)},
    ]
