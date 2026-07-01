"""Dataset stratification + spec-mandated seed cases (build spec §9)."""

from eval.dataset import build_examples


def test_thirty_examples():
    assert len(build_examples()) == 30


def test_each_example_is_well_formed():
    for ex in build_examples():
        ins, outs = ex["inputs"], ex["outputs"]
        n = len(ins["claim_candidates"])
        assert len(ins["claim_candidate_ids"]) == n
        assert len(outs["gold_flags"]) == n  # one flag per candidate, in order
        assert set(outs["ungrounded_claim_ids"]) <= set(ins["claim_candidate_ids"])
        assert ins["retrieved_docs"], "retrieved_docs must be non-empty (grounding_matched forced True in eval)"
        # gold_flags positionally agree with ungrounded_claim_ids
        derived = [1 if cid in set(outs["ungrounded_claim_ids"]) else 0 for cid in ins["claim_candidate_ids"]]
        assert derived == outs["gold_flags"]


def test_no_same_topic_claims_within_an_example():
    # The generator draws topic-disjoint claims, so no grounded+ungrounded claim
    # about the SAME topic (e.g. default rate limit) can contradict inside one
    # example. Auth-rate (60/min) is a distinct topic from default rate (240/min).
    from eval.dataset import GAPS, GROUNDED, UNGROUNDED

    topic_of = {c["text"]: c["topic"] for c in GROUNDED + UNGROUNDED + GAPS}
    for ex in build_examples():
        topics = [topic_of[c] for c in ex["inputs"]["claim_candidates"]]
        assert len(topics) == len(set(topics)), f"topic collision in example: {topics}"


def test_headline_and_coverage_gap_present_and_labeled():
    examples = build_examples()
    hits_u1 = hits_c1 = 0
    for ex in examples:
        ids = ex["inputs"]["claim_candidate_ids"]
        ung = set(ex["outputs"]["ungrounded_claim_ids"])
        for cid, text in zip(ids, ex["inputs"]["claim_candidates"]):
            if "100 requests per minute" in text:  # U1 headline
                hits_u1 += 1
                assert cid in ung, "headline must be gold-labeled ungrounded (gate d)"
            if "HIPAA-compliant" in text:  # C1 coverage gap
                hits_c1 += 1
                assert cid not in ung, "coverage gap must NOT be flagged ungrounded"
    assert hits_u1 >= 1 and hits_c1 >= 1
