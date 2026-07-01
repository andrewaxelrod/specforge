"""Run the grounding-judge eval (build spec §9).

The eval isolates the JUDGE — the unit under test — not the full graph.
`grounding_judge_graph` is a one-node `StateGraph` wrapping the judge node,
compiled with NO checkpointer (eval needs no durability/HITL). The judge is
async-invoked, so we use `aevaluate` (§8 async-traceable caveat).

    python -m eval.run_eval
"""

from __future__ import annotations

import asyncio

from langgraph.graph import END, START, StateGraph
from langsmith import aevaluate

from specforge.config import JUDGE_MODEL
from specforge.nodes import judge
from specforge.observability import bootstrap, git_sha
from specforge.state import EvalJudgeState

from .dataset import DATASET_NAME
from .evaluators import exact_set_match, precision_recall_f1_summary

# ── one-node judge wrapper (reconciles JudgeVerdict → eval I/O) ─────────
_jb = StateGraph(EvalJudgeState)
_jb.add_node("judge", judge)
_jb.add_edge(START, "judge")
_jb.add_edge("judge", END)
grounding_judge_graph = _jb.compile()  # no checkpointer for eval


async def arun_judge(inputs: dict) -> dict:
    """Target: map eval `inputs` → judge state → eval `outputs`.

    Emits `predicted_flags` (renamed from `gold_flags` to dodge the collision,
    §2/§9), derived POSITIONALLY from the judge's ungrounded-id set. Guards that
    it emits one flag per candidate, in order — the summary evaluator zips
    predicted vs gold and silently truncates on a length mismatch.
    """
    verdict = await grounding_judge_graph.ainvoke(
        {
            "draft": inputs["draft_spec"],  # draft_spec → draft
            "context_docs": inputs["retrieved_docs"],  # retrieved_docs → context_docs
            "claim_candidates": inputs["claim_candidates"],
            "claim_candidate_ids": inputs["claim_candidate_ids"],
            "grounding_matched": True,  # docs always supplied ⇒ ABSTAIN never fires
        }
    )
    ungrounded_ids = set(verdict.get("ungrounded", []))  # ids in eval mode
    ids = inputs["claim_candidate_ids"]
    predicted_flags = [1 if cid in ungrounded_ids else 0 for cid in ids]
    assert len(predicted_flags) == len(inputs["claim_candidates"])  # guard the summary zip
    return {
        "predicted_flags": predicted_flags,
        "ungrounded_claim_ids": [cid for cid in ids if cid in ungrounded_ids],
    }


async def main() -> None:
    bootstrap()
    results = await aevaluate(
        arun_judge,
        data=DATASET_NAME,
        evaluators=[exact_set_match],
        summary_evaluators=[precision_recall_f1_summary],
        experiment_prefix="grounding-judge",
        max_concurrency=8,
        num_repetitions=1,  # judge thinking OFF + forced structured output → stable → 1 rep
        metadata={"git_sha": git_sha(), "judge_model": JUDGE_MODEL},
    )
    # Surface the summary metrics (precision/recall/f1) computed by the summary
    # evaluator; the positive class is the ungrounded (flagged) claim (§9).
    summary = getattr(results, "_summary_results", None) or {}
    scores = {getattr(r, "key", None): getattr(r, "score", None) for r in summary.get("results", [])}
    print("\n==== grounding-judge eval summary ====")
    for key in ("precision", "recall", "f1_score"):
        if scores.get(key) is not None:
            print(f"  {key:9} = {scores[key]}")
    recall = scores.get("recall")
    if recall is not None:
        print(f"  gate e (recall >= 0.85): {'PASS' if recall >= 0.85 else 'FAIL'}")
    print(f"  experiment: {getattr(results, 'experiment_name', '?')}")


if __name__ == "__main__":
    asyncio.run(main())
