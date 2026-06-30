# LangSmith Evaluation Design: LLM-as-Judge for Grounding/Hallucination Detection

> **Stack:** LangGraph + LangChain (`langchain-anthropic`) + LangSmith + FAISS + Perplexity API  
> **SDK versions:** `langsmith>=0.2.0`, `openevals>=0.2.0`, `langchain-anthropic>=1.1.0`  
> **Scope:** Offline evaluation of an LLM-as-judge that classifies per-claim groundedness in software-spec convention checks  
> **Date compiled:** June 2026

***

## Executive Summary

The task is to evaluate a secondary LLM judge that reads (a) a drafted software spec and (b) a set of retrieved "company standard" documents, then flags each convention-level claim—security, validation, API-contract, and auditing rules—as either *grounded* (supported by a retrieved standard) or *ungrounded* (invented or absent from the corpus). Measuring the judge's precision, recall, and F1 against human gold labels requires constructing a labeled LangSmith dataset, writing per-example and summary evaluators against the current Python SDK (v0.2+), and accounting for the non-determinism inherent in any judge running at temperature > 0 or with extended thinking. This document provides the complete implementation plan with exact API names, code-level detail, and explicit flags wherever the API is in flux or where design choices are inferred rather than sourced.

***

## 1. Dataset Construction

### 1.1 Example Schema

Each example in the LangSmith dataset must encode: the draft spec fragment, the retrieved standard snippets available to the judge, the judge's output (a list of flagged claims), and gold labels.

```python
# Conceptual schema per example
{
    "inputs": {
        "draft_spec": str,           # the drafted requirement/section under review
        "retrieved_docs": list[str], # FAISS-retrieved company standard chunks
        "claim_candidates": list[str] # the specific convention claims to classify
    },
    "outputs": {
        # reference (gold) labels — list of booleans or ints (1=ungrounded, 0=grounded)
        "gold_flags": list[int],
        # For exact-set evaluation, also store as a set:
        "ungrounded_claim_ids": list[str]  # indices or short IDs of ungrounded claims
    },
    "metadata": {
        "difficulty": "easy|medium|hard",
        "claim_types": list[str],  # e.g. ["security","validation","api_contract","audit"]
        "source": str              # how the example was created
    }
}
```

The `inputs` dict maps to what gets passed to your target function; `outputs` holds the ground truth for evaluators. Metadata is for filtering and slicing results in the LangSmith UI.[^1]

### 1.2 Dataset Size for a Take-Home-Scale Project

For a take-home/prototype scale, 25–50 examples is sufficient to produce meaningful precision/recall signal. A practical breakdown:

| Stratum | Count | Rationale |
|---|---|---|
| All claims grounded (clean spec) | 8–10 | Sets recall baseline |
| Mix of grounded + 1–2 ungrounded | 10–15 | Primary test case |
| Majority ungrounded (fabricated spec) | 8–10 | Stress-tests precision |
| Edge cases (partial grounding, vague claims) | 5–8 | Tests robustness |

With `num_repetitions=3` (see §4), 30 examples yield 90 runs, which gives stable mean ± standard deviation per metric. Below 20 examples, variance dominates.

### 1.3 Uploading via the Python SDK

The recommended path uses `Client.create_dataset()` followed by `Client.create_examples()`, which accepts a single `examples` list in the v0.2+ API. The older pattern of passing separate `inputs=`, `outputs=` lists still works but is flagged as legacy.[^2][^3]

```python
from langsmith import Client

ls_client = Client()

# Step 1: Create the dataset
dataset = ls_client.create_dataset(
    dataset_name="grounding-judge-eval-v1",
    description="Gold-labeled grounding/hallucination detection for convention claims",
)

# Step 2: Define examples in the new unified schema
examples = [
    {
        "inputs": {
            "draft_spec": "All API endpoints must validate JWT tokens using RS256.",
            "retrieved_docs": [
                "Standard SEC-401: Bearer tokens must use HS256 or RS256 algorithms.",
                "Standard VAL-12: Request bodies must be validated against JSON Schema.",
            ],
            "claim_candidates": [
                "JWT validation required",
                "RS256 algorithm required",
                "JSON Schema validation required",  # not in draft — potential ungrounded
            ],
        },
        "outputs": {
            "gold_flags": [0, 0, 1],  # 0=grounded, 1=ungrounded
            "ungrounded_claim_ids": ["JSON Schema validation required"],
        },
        "metadata": {
            "difficulty": "medium",
            "claim_types": ["security", "validation"],
            "source": "manual",
        },
    },
    # ... more examples
]

# Step 3: Batch upload — preferred over create_example() in a loop
response = ls_client.create_examples(
    dataset_name="grounding-judge-eval-v1",
    examples=examples,
)
# Returns {"example_ids": [...]}
```

> **API flux flag:** The `create_examples()` method was updated in mid-2024 to accept a unified `examples` list. The old positional-list signature (`inputs=[...]`, `outputs=[...]`, etc.) still works as of langsmith 0.3.x but is soft-deprecated. Prefer the `examples=[...]` form.[^2]

***

## 2. Evaluator Design

### 2.1 Architecture Decision: Custom vs. Built-in

LangSmith offers several evaluator primitives:[^4][^5]

| Evaluator Type | Class / Import | Use Case |
|---|---|---|
| Simple function (v0.2+) | plain Python function | Most common; cleanest |
| Legacy `RunEvaluator` | `langsmith.evaluation.run_evaluator` | Needed if you need full `Run` object |
| `LLMEvaluator` class | `langsmith.evaluation.llm_evaluator.LLMEvaluator` | **Deprecated as of 0.5.0** — use `openevals` instead[^5] |
| `openevals` factory | `openevals.llm.create_llm_as_judge` | Current recommended path for LLM-as-judge[^6] |
| Summary evaluator | plain function with `list[dict]` args | Dataset-level aggregate metrics |

For this task you need **two layers**:
1. A **per-example correctness evaluator** that compares the judge's output set to the gold label set.
2. A **summary evaluator** that accumulates TP/FP/FN counts across all examples to compute precision, recall, and F1.

### 2.2 Per-Example Evaluators

In SDK v0.2+, custom evaluators are plain Python functions accepting `inputs`, `outputs`, and `reference_outputs` as dicts. The function returns a `bool`, `float`, or `dict` with `{"key": ..., "score": ...}`.[^1]

#### Exact-set match evaluator

```python
def exact_set_match(
    outputs: dict,
    reference_outputs: dict,
) -> dict:
    """
    Compares the judge's flagged-ungrounded set to gold.
    Returns per-example Jaccard similarity and a binary 'perfect_match' flag.
    """
    predicted: set = set(outputs.get("ungrounded_claim_ids", []))
    gold: set = set(reference_outputs.get("ungrounded_claim_ids", []))

    intersection = predicted & gold
    union = predicted | gold
    jaccard = len(intersection) / len(union) if union else 1.0
    perfect = 1 if predicted == gold else 0

    return [
        {"key": "jaccard_similarity", "score": jaccard},
        {"key": "perfect_set_match", "score": perfect},
    ]
```

Returning a `list[dict]` lets one evaluator emit multiple metrics per run.[^7]

#### LLM-as-meta-judge evaluator (openevals)

When exact-set match is too strict (e.g., paraphrased claim text), use an LLM meta-judge:

```python
from openevals.llm import create_llm_as_judge

GROUNDING_META_PROMPT = """\
You are evaluating a grounding judge's output.

Gold ungrounded claims:
{reference_outputs}

Predicted ungrounded claims:
{outputs}

Score 1 if the predicted set covers all gold ungrounded claims without major false positives.
Score 0 otherwise. Explain your reasoning briefly.
"""

meta_judge_evaluator = create_llm_as_judge(
    prompt=GROUNDING_META_PROMPT,
    feedback_key="meta_judge_correct",
    model="openai:o3-mini",   # or "anthropic:claude-sonnet-4-6"
    continuous=False,
)
```

> **⚠️ Inferred:** The openevals `HALLUCINATION_PROMPT` and `RAG_GROUNDEDNESS_PROMPT` are the closest prebuilt matches to this task. The `RAG_GROUNDEDNESS_PROMPT` measures whether generated output agrees with retrieved context — directly analogous to verifying a claim against a retrieved standard. It is recommended to adapt `RAG_GROUNDEDNESS_PROMPT` as your starting template and customize it for per-claim classification rather than full-response scoring.[^8]

### 2.3 Summary Evaluators for Precision, Recall, F1

Summary evaluators receive `outputs: list[dict]` and `reference_outputs: list[dict]` across the entire experiment. They cannot be per-example; they run once after all examples complete.[^9]

```python
from langsmith.schemas import Run, Example

def precision_recall_f1_summary(
    outputs: list[dict],
    reference_outputs: list[dict],
) -> list[dict]:
    """
    Computes token-level TP/FP/FN across all examples for the
    'flagged-ungrounded' class. Returns precision, recall, and F1.
    """
    true_positives = 0
    false_positives = 0
    false_negatives = 0

    for out, ref in zip(outputs, reference_outputs):
        predicted_flags: list[int] = out.get("gold_flags", [])
        gold_flags: list[int] = ref.get("gold_flags", [])

        for pred, gold in zip(predicted_flags, gold_flags):
            if pred == 1 and gold == 1:
                true_positives += 1
            elif pred == 1 and gold == 0:
                false_positives += 1
            elif pred == 0 and gold == 1:
                false_negatives += 1

    precision = (
        true_positives / (true_positives + false_positives)
        if (true_positives + false_positives) > 0
        else 0.0
    )
    recall = (
        true_positives / (true_positives + false_negatives)
        if (true_positives + false_negatives) > 0
        else 0.0
    )
    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall) > 0
        else 0.0
    )

    return [
        {"key": "precision", "score": precision},
        {"key": "recall", "score": recall},
        {"key": "f1_score", "score": f1},
    ]
```

This pattern is directly documented by LangSmith's summary evaluator guide and the official F1-score example.[^9]

> **⚠️ API flux flag:** LangSmith SDK versions prior to late-2024 had a bug where summary evaluator results were not displayed in the web UI. The issue was fixed in recent releases; upgrading to the latest langsmith version resolves this. If summary scores are missing from the UI, verify `langsmith>=0.2.0`.[^10]

### 2.4 Per-Example vs. Summary Evaluator Decision Matrix

| Metric | Layer | Evaluator Type |
|---|---|---|
| Jaccard similarity per example | Per-example | Custom function → `list[dict]` |
| Perfect set match (binary) | Per-example | Custom function → `dict` |
| LLM meta-judge correctness | Per-example | `create_llm_as_judge` from openevals |
| Precision across dataset | Summary | `summary_evaluators=` param |
| Recall across dataset | Summary | `summary_evaluators=` param |
| F1 across dataset | Summary | `summary_evaluators=` param |

***

## 3. Evaluation Harness

### 3.1 Target Function

The target function wraps your LangGraph judge agent. It receives `inputs: dict` and returns `outputs: dict` whose schema matches what your evaluators expect.[^11]

```python
# Assume your LangGraph grounding-judge graph is importable
from my_project.judge_graph import grounding_judge_graph  # StateGraph compiled

def run_judge(inputs: dict) -> dict:
    """
    Target function for LangSmith evaluate().
    Invokes the LangGraph grounding-judge on a single example.
    """
    result = grounding_judge_graph.invoke({
        "draft_spec": inputs["draft_spec"],
        "retrieved_docs": inputs["retrieved_docs"],
        "claim_candidates": inputs["claim_candidates"],
    })
    return {
        "gold_flags": result["predicted_flags"],           # list[int]
        "ungrounded_claim_ids": result["ungrounded_ids"],  # list[str]
    }
```

### 3.2 The `evaluate()` Call

As of SDK v0.2+, both `langsmith.evaluate` (module-level) and `Client.evaluate` are available and functionally equivalent for offline evaluation. The v0.2 release unified pairwise, standard, and existing-experiment evaluation into a single `evaluate()` method.[^12][^13][^14][^11]

```python
from langsmith import Client, evaluate

ls_client = Client()

results = ls_client.evaluate(
    run_judge,                          # target: Callable[[dict], dict]
    data="grounding-judge-eval-v1",     # dataset name, ID, or list of Examples
    evaluators=[
        exact_set_match,                # per-example, returns list[dict]
        meta_judge_evaluator,           # per-example, returns dict
    ],
    summary_evaluators=[
        precision_recall_f1_summary,    # dataset-level, returns list[dict]
    ],
    experiment_prefix="grounding-judge-v1",
    description="Baseline grounding judge with Claude Sonnet 4.6, temp=0",
    max_concurrency=4,                  # run up to 4 examples concurrently
    num_repetitions=3,                  # repeat each example 3 times (see §4)
    upload_results=True,                # set False for local smoke-testing
    metadata={
        "judge_model": "claude-sonnet-4-6",
        "retriever": "FAISS-cosine",
        "judge_temperature": 0.0,
    },
)

print(results)
# ExperimentResults object; follow the printed URL to view in LangSmith UI
```

**Key signature parameters documented in the official reference:**[^11]

| Parameter | Type | Default | Notes |
|---|---|---|---|
| `target` | `Callable` or `Runnable` or experiment ID | required | First positional arg |
| `data` | dataset name / ID / `list[Example]` / generator | `None` | |
| `evaluators` | `list[Callable]` | `None` | Per-example functions |
| `summary_evaluators` | `list[Callable]` | `None` | Dataset-level functions |
| `experiment_prefix` | `str` | `None` | Prefixes auto-generated experiment name |
| `description` | `str` | `None` | Free-text description |
| `max_concurrency` | `int` | `0` (sequential) | `None` = unlimited |
| `num_repetitions` | `int` | `1` | Re-runs each example N times |
| `upload_results` | `bool` | `True` | Set `False` for local-only runs |
| `metadata` | `dict` | `None` | Attached to experiment record |
| `error_handling` | `str` | `"log"` | `"log"` or `"raise"` |

### 3.3 Async Variant

For async judge implementations (e.g., using `aevaluate()` when the LangGraph graph uses async nodes):

```python
import asyncio
from langsmith import aevaluate

async def arun_judge(inputs: dict) -> dict:
    result = await grounding_judge_graph.ainvoke({...})
    return {...}

async def main():
    results = await aevaluate(
        arun_judge,
        data="grounding-judge-eval-v1",
        evaluators=[exact_set_match, meta_judge_evaluator],
        summary_evaluators=[precision_recall_f1_summary],
        experiment_prefix="grounding-judge-v1-async",
        max_concurrency=8,
        num_repetitions=3,
    )

asyncio.run(main())
```

The `aevaluate()` concurrency model uses a semaphore with `max_concurrency` limiting the number of concurrent *example tasks* (each task runs target + all evaluators for one example).[^15]

### 3.4 Adding Evaluators to an Existing Experiment

If you want to apply new evaluators without re-running the judge, pass the experiment name or ID as the `target`:[^16]

```python
results = ls_client.evaluate(
    "grounding-judge-v1:abc123",   # existing experiment name:hash
    evaluators=[new_metric],
)
```

***

## 4. Reproducibility — Non-Deterministic Judge

### 4.1 `num_repetitions` and Variance Reporting

Because the grounding judge uses an LLM (and may operate at `temperature > 0` or with extended thinking), its outputs are non-deterministic. LangSmith's `num_repetitions` parameter re-runs both the target function *and* all per-example evaluators for each example N times.[^17][^15]

```python
results = ls_client.evaluate(
    run_judge,
    data="grounding-judge-eval-v1",
    evaluators=[exact_set_match],
    summary_evaluators=[precision_recall_f1_summary],
    num_repetitions=5,  # each of 30 examples runs 5 times → 150 total runs
    experiment_prefix="grounding-judge-v1-rep5",
)
```

In the LangSmith UI, per-example evaluator scores display the **mean** across repetitions; clicking the score shows individual run values and the standard deviation. A coefficient of variation (CV = std/mean) below 0.15 on F1 indicates sufficient stability; above 0.25 suggests you need more repetitions or should lower temperature.[^17]

**Practical guidance on repetition count:**
- `temperature=0` judge: `num_repetitions=1` is sufficient (deterministic).
- `temperature=0.3` judge: `num_repetitions=3–5` for take-home scale.
- Extended-thinking judge: `num_repetitions=5–10`; thinking stochasticity can dominate output variance. With 30 examples × 5 reps = 150 runs, you can report mean F1 ± 1 standard deviation with reasonable confidence.

> **⚠️ Note:** `num_repetitions` multiplies *total API cost* by N. Budget accordingly when using a reasoning-heavy Anthropic model.

### 4.2 Extended Thinking in `langchain-anthropic`

The `ChatAnthropic` class (from `langchain-anthropic`) exposes extended thinking via the `thinking` constructor parameter.[^18]

**For pre-4.6 Sonnet/Haiku models (manual budget):**

```python
from langchain_anthropic import ChatAnthropic

# Sonnet 4.6 and earlier: budget_tokens is deprecated but still functional
judge_llm = ChatAnthropic(
    model="claude-sonnet-4-6",
    max_tokens=8000,
    thinking={"type": "enabled", "budget_tokens": 3000},
    # NOTE: temperature is NOT set here — see incompatibility below
)
```

**For Opus 4.6+ and newer models (adaptive thinking):**

```python
judge_llm = ChatAnthropic(
    model="claude-opus-4-8",
    max_tokens=8000,
    thinking={"type": "adaptive"},
)
```

> **⚠️ Critical API constraint — cite from official Anthropic docs:** Extended thinking is **incompatible with `temperature` modifications**. The Anthropic API docs explicitly state: *"Thinking isn't compatible with `temperature` or `top_k` modifications as well as forced tool use."* When `thinking` is enabled, you cannot set `temperature` to anything other than the default (1.0 is what the API enforces internally). This means you cannot set `temperature=0` to reduce stochasticity when using extended thinking — `num_repetitions` is the primary variance-control mechanism in that mode.[^19]

> **⚠️ Additionally:** The `budget_tokens` parameter is **deprecated** on Claude Opus 4.6 and Claude Sonnet 4.6, and will be removed in a future release. For those models use `{"type": "adaptive"}`. The `budget_tokens` field has been removed entirely on Opus 4.7+ models — passing it causes a 400 error.[^20]

### 4.3 `with_structured_output` Method String

`ChatAnthropic.with_structured_output()` in `langchain-anthropic` accepts a `method` parameter with two valid options:[^21]

| `method` value | Mechanism | Notes |
|---|---|---|
| `"function_calling"` | Forced tool call (default) | Works with all Claude models; more robust |
| `"json_schema"` | Native Anthropic structured output | Requires compatible model; lower latency overhead |

```python
from pydantic import BaseModel
from langchain_anthropic import ChatAnthropic

class GroundingJudgeOutput(BaseModel):
    """Structured output schema for the grounding judge."""
    claim_classifications: list[dict]  # [{"claim_id": str, "grounded": bool, "rationale": str}]
    ungrounded_claim_ids: list[str]

# Default: function_calling (most compatible)
judge_structured = judge_llm.with_structured_output(
    GroundingJudgeOutput,
    method="function_calling",  # default; can omit
)

# Alternative: json_schema (Claude's native structured output)
judge_structured_json = judge_llm.with_structured_output(
    GroundingJudgeOutput,
    method="json_schema",
)
```

> **⚠️ Critical incompatibility between extended thinking and structured output:** When `thinking` is enabled on `ChatAnthropic`, using `with_structured_output(method="function_calling")` requires `tool_choice="auto"` (the default). Forced tool use (`tool_choice="any"` or specifying a tool name) is **explicitly incompatible with extended thinking** per the Anthropic API docs: *"Tool use with thinking only supports `tool_choice: {\"type\": \"auto\"}` or `tool_choice: {\"type\": \"none\"}`."* This means `with_structured_output` works with thinking *only* if the underlying tool_choice remains `auto`. If you observe the judge sometimes producing raw text rather than structured output, this is the failure mode — fall back to prompt-engineered JSON extraction for thinking-mode judges.[^19]

> **⚠️ Inferred:** The LangChain reference docs show `method: Literal['function_calling', 'json_schema']` with `'function_calling'` as the default. The `json_mode` option seen in some older tutorials is **not listed** in the current `langchain-anthropic` API reference and should not be used.[^21]

***

## 5. Reference Recipes

### 5.1 `openevals` Grounding / Hallucination Evaluators

The `openevals` package (v0.2.0, April 2026) is now the **officially recommended path** for LLM-as-judge evaluators in LangSmith. The old `LLMEvaluator` class in `langsmith.evaluation.llm_evaluator` is deprecated as of 0.5.0 in favor of `openevals`.[^5][^6]

**Most relevant prebuilt prompts for this task:**

```python
from openevals.prompts import (
    RAG_GROUNDEDNESS_PROMPT,  # checks if output is grounded in retrieved context
    HALLUCINATION_PROMPT,     # checks for invented facts against a context
)
```

`RAG_GROUNDEDNESS_PROMPT` takes `outputs` and `context` as variables, measures whether generated output agrees with retrieved context — exactly the check your grounding judge performs. Adapting it:[^8]

```python
from openevals.llm import create_llm_as_judge
from openevals.prompts import RAG_GROUNDEDNESS_PROMPT

# Adapt the prebuilt prompt for per-claim classification
groundedness_evaluator = create_llm_as_judge(
    prompt=RAG_GROUNDEDNESS_PROMPT,  # or a customized version
    feedback_key="groundedness_meta",
    model="openai:o3-mini",  # cheaper, fast judge for the meta-eval
    continuous=False,
)
```

You can also pass a `ChatAnthropic` instance directly via the `judge` parameter:[^8]

```python
from langchain_anthropic import ChatAnthropic
from openevals.llm import create_llm_as_judge

meta_judge_claude = create_llm_as_judge(
    prompt=RAG_GROUNDEDNESS_PROMPT,
    judge=ChatAnthropic(model="claude-sonnet-4-6", temperature=0),
    feedback_key="groundedness_meta",
)
```

### 5.2 LangSmith Off-the-Shelf Hallucination Evaluator (UI)

LangSmith's built-in evaluator templates (accessible via the **+ Evaluator** panel in the UI) include a prebuilt **Hallucination** evaluator that checks whether a RAG response contains information not present in the retrieved documents. While this is a UI-level feature, it can be adapted to offline evaluation by using the same prompt pattern via `openevals`.[^22][^23]

### 5.3 Minimal End-to-End Runnable Example

```python
"""
Minimal runnable harness for grounding-judge evaluation.
Requirements: langsmith>=0.2.0, openevals>=0.2.0, langchain-anthropic>=1.1.0
"""
import os
from langsmith import Client
from openevals.llm import create_llm_as_judge
from openevals.prompts import RAG_GROUNDEDNESS_PROMPT

os.environ["LANGSMITH_TRACING"] = "true"
# LANGSMITH_API_KEY, ANTHROPIC_API_KEY set in environment

ls_client = Client()

# ── 1. Dataset (create once, skip if it already exists) ──────────────────────
dataset_name = "grounding-judge-eval-v1"

try:
    dataset = ls_client.read_dataset(dataset_name=dataset_name)
except Exception:
    dataset = ls_client.create_dataset(dataset_name=dataset_name)
    ls_client.create_examples(
        dataset_name=dataset_name,
        examples=[
            {
                "inputs": {
                    "draft_spec": "All endpoints must use OAuth2 with PKCE flow.",
                    "retrieved_docs": [
                        "Standard SEC-200: OAuth2 with PKCE is required for public clients.",
                    ],
                    "claim_candidates": [
                        "OAuth2 required",
                        "PKCE flow required",
                        "mTLS required",  # fabricated — not in any standard
                    ],
                },
                "outputs": {
                    "gold_flags": [0, 0, 1],
                    "ungrounded_claim_ids": ["mTLS required"],
                },
                "metadata": {"difficulty": "easy"},
            },
            # ... add more examples
        ],
    )

# ── 2. Target function ────────────────────────────────────────────────────────
from langchain_anthropic import ChatAnthropic
from pydantic import BaseModel

class JudgeOutput(BaseModel):
    claim_verdicts: list[dict]  # [{"claim": str, "grounded": bool}]
    ungrounded_claim_ids: list[str]

judge_llm = ChatAnthropic(
    model="claude-sonnet-4-6",
    temperature=0,  # deterministic; use num_repetitions=1
    max_tokens=2048,
)
structured_judge = judge_llm.with_structured_output(JudgeOutput, method="function_calling")

JUDGE_PROMPT = """\
You are a grounding checker for software specifications.

Retrieved company standards:
{retrieved_docs}

Draft specification claims to evaluate:
{claim_candidates}

For each claim, determine if it is explicitly supported by the retrieved standards.
Return a JSON object with claim verdicts and the list of ungrounded claim IDs.
"""

def run_judge(inputs: dict) -> dict:
    response: JudgeOutput = structured_judge.invoke(
        JUDGE_PROMPT.format(
            retrieved_docs="\n".join(inputs["retrieved_docs"]),
            claim_candidates="\n".join(inputs["claim_candidates"]),
        )
    )
    return {
        "gold_flags": [
            1 if not v["grounded"] else 0
            for v in response.claim_verdicts
        ],
        "ungrounded_claim_ids": response.ungrounded_claim_ids,
    }

# ── 3. Per-example evaluator ─────────────────────────────────────────────────
def exact_set_match(outputs: dict, reference_outputs: dict) -> list[dict]:
    predicted = set(outputs.get("ungrounded_claim_ids", []))
    gold = set(reference_outputs.get("ungrounded_claim_ids", []))
    union = predicted | gold
    jaccard = len(predicted & gold) / len(union) if union else 1.0
    return [
        {"key": "jaccard_similarity", "score": jaccard},
        {"key": "perfect_set_match", "score": 1 if predicted == gold else 0},
    ]

# ── 4. Summary evaluator (F1) ─────────────────────────────────────────────────
def f1_summary(outputs: list[dict], reference_outputs: list[dict]) -> list[dict]:
    tp = fp = fn = 0
    for out, ref in zip(outputs, reference_outputs):
        for p, g in zip(out.get("gold_flags", []), ref.get("gold_flags", [])):
            if p == 1 and g == 1: tp += 1
            elif p == 1 and g == 0: fp += 1
            elif p == 0 and g == 1: fn += 1
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0
    return [
        {"key": "precision", "score": round(precision, 4)},
        {"key": "recall", "score": round(recall, 4)},
        {"key": "f1_score", "score": round(f1, 4)},
    ]

# ── 5. Run evaluation ─────────────────────────────────────────────────────────
results = ls_client.evaluate(
    run_judge,
    data=dataset_name,
    evaluators=[exact_set_match],
    summary_evaluators=[f1_summary],
    experiment_prefix="grounding-judge-baseline",
    description="Claude Sonnet 4.6, temp=0, function_calling structured output",
    max_concurrency=4,
    num_repetitions=1,   # increase to 3–5 if using temperature > 0
    metadata={"judge_model": "claude-sonnet-4-6", "temperature": 0.0},
)

print(f"Experiment URL: {results.experiment_name}")
```

***

## 6. API Flux, Inferences, and Community Divergence Summary

| Item | Status | Recommendation |
|---|---|---|
| `Client.evaluate()` vs `langsmith.evaluate()` | Both work; functionally equivalent as of v0.2[^1][^11] | Prefer `client.evaluate()` for explicitness |
| `LLMEvaluator` class | **Deprecated** as of langsmith 0.5.0[^5] | Use `openevals.llm.create_llm_as_judge` |
| `create_examples(examples=[...])` | New preferred API; old `inputs=`/`outputs=` args soft-deprecated[^2][^24] | Use new `examples=` form |
| `budget_tokens` in extended thinking | Deprecated on Sonnet 4.6/Opus 4.6; removed on Opus 4.7+[^20] | Use `{"type": "adaptive"}` on newer models |
| Extended thinking + `temperature` | Incompatible; Anthropic API enforces this[^19] | Do not set `temperature` with thinking enabled |
| Extended thinking + `with_structured_output` | Works only with `tool_choice="auto"` (default); forced tool use breaks it[^19] | Use default; do not set `tool_choice="any"` |
| `with_structured_output(method=...)` | Valid values: `"function_calling"` (default), `"json_schema"`[^21] | `"json_mode"` is not a valid option in current `langchain-anthropic` |
| `num_repetitions` parameter | Fully documented and supported[^17][^15][^11] | Use for non-deterministic judges |
| Summary evaluator UI display | Was broken in some 2024 SDK versions; fixed in recent releases[^10] | Upgrade to latest langsmith |
| `openevals` as canonical eval library | Official LangChain/LangSmith recommendation as of 2026[^5][^6] | Prefer over rolling custom LLM-as-judge |
| `RAG_GROUNDEDNESS_PROMPT` vs `HALLUCINATION_PROMPT` | Both available in `openevals.prompts`[^8] | Use `RAG_GROUNDEDNESS_PROMPT` for standards-vs-spec grounding |

***

## 7. Metric Definitions

All metrics are computed over the *flagged-ungrounded* class (positive = ungrounded claim):

\[
\text{Precision} = \frac{TP}{TP + FP}
\]

\[
\text{Recall} = \frac{TP}{TP + FN}
\]

\[
F_1 = \frac{2 \cdot \text{Precision} \cdot \text{Recall}}{\text{Precision} + \text{Recall}}
\]

Where:
- **TP** — judge correctly flags a claim as ungrounded (gold = ungrounded, pred = ungrounded)
- **FP** — judge falsely flags a grounded claim (gold = grounded, pred = ungrounded) — indicates overly aggressive judge
- **FN** — judge misses an ungrounded claim (gold = ungrounded, pred = grounded) — indicates judge is too trusting

For a security-relevant convention checker, **recall should be prioritized** (missing an ungrounded claim is more dangerous than a false positive), so target recall ≥ 0.85 as a primary acceptance criterion.

***

## 8. Viewing and Comparing Results

After running `evaluate()`, LangSmith generates a direct URL to the experiment comparison view. To compare two judge versions programmatically:

```python
# Compare two experiments on the same dataset
results = ls_client.evaluate(
    ("grounding-judge-v1:abc123", "grounding-judge-v2:def456"),
    # No target function needed for comparative eval
    evaluators=[exact_set_match],
)
```

This uses the `evaluate_comparative()` path unified into `evaluate()` in v0.2.[^12][^1]

To view standard deviation on repetitions: in the LangSmith UI, hover over any feedback score column header in the experiment table; a tooltip shows mean ± std across repetitions. Clicking the score reveals per-run values.[^17]

---

## References

1. [Easier evaluations with LangSmith SDK v0.2](https://www.langchain.com/blog/easier-evaluations-with-langsmith-sdk-v0-2) - We've released a v0.2 of the LangSmith SDKs with various evaluations and performance improvements.

2. [create_examples | langsmith - LangChain Reference Docs](https://reference.langchain.com/python/langsmith/client/Client/create_examples) - Python API reference for client.Client.create_examples in langsmith. Part of the LangChain ecosystem...

3. [langsmith.client.Client.create_examples#](https://langsmith-sdk.readthedocs.io/en/latest/client/langsmith.client.Client.create_examples.html)

4. [evaluation | langsmith - LangChain Reference Docs](https://reference.langchain.com/python/langsmith/evaluation) - Python API reference for evaluation in langsmith. Part of the LangChain ecosystem.

5. [llm_evaluator | langsmith](https://reference.langchain.com/python/langsmith/evaluation/llm_evaluator) - Python API reference for evaluation.llm_evaluator in langsmith. Part of the LangChain ecosystem.

6. [Quickly Start Evaluating LLMs With OpenEvals - LangChain](https://www.langchain.com/blog/evaluating-llms-with-openevals) - Evaluate LLMs with OpenEvals and AgentEvals—pre-built evaluators for LLM-as-judge, structured data, ...

7. [How to return multiple scores in one evaluator - Docs by LangChain](https://docs.langchain.com/langsmith/multiple-scores)

8. [langchain-ai/openevals: Readymade evaluators for your LLM apps](https://github.com/langchain-ai/openevals) - This package is to help provide a starting point for you to write evals for your LLM applications, f...

9. [How to define a summary evaluator - Docs by LangChain](https://docs.langchain.com/langsmith/summary)

10. [Summary Evaluation is not visible on Experiments WebUI · Issue #830 · langchain-ai/langsmith-sdk](https://github.com/langchain-ai/langsmith-sdk/issues/830) - I implemented this following the video, but the f1-score is not displayed on the WebUI. https://www....

11. [evaluate | langsmith - LangChain Reference](https://reference.langchain.com/python/langsmith/client/Client/evaluate) - Python API reference for client.Client.evaluate in langsmith. Part of the LangChain ecosystem.

12. [Changelog | 🛠️ LangSmith SDK v0.2: Simplified evaluators](https://changelog.langchain.com/announcements/langsmith-sdk-v0-2-simplified-evaluators-and-improved-performance) - We've recently released v0.2 of our LangSmith SDKs (Python and TypeScript) with a number of quality-...

13. [LangSmith SDK v0.2 Enhances Evaluation Experience with New ...](https://blockchain.news/news/langsmith-sdk-v0-2-enhances-evaluation-experience) - LangSmith SDK v0.2 introduces simplified evaluation methods, improved performance, and enhanced docu...

14. [How to run an evaluation locally (Python only) - Docs by LangChain](https://docs.langchain.com/langsmith/local)

15. [Experiment configuration - Docs by LangChain](https://docs.langchain.com/langsmith/experiment-configuration) - Configure repetitions by passing the num_repetitions argument to evaluate / aevaluate (Python, TypeS...

16. [How to add evaluators to an existing experiment (Python only)](https://docs.langchain.com/langsmith/evaluate-existing-experiment)

17. [How to evaluate with repetitions - Docs by LangChain](https://docs.langchain.com/langsmith/repetition) - Running multiple repetitions can give a more accurate estimate of the performance of your system sin...

18. [ChatAnthropic integration - Docs by LangChain](https://docs.langchain.com/oss/python/integrations/chat/anthropic) - Extended thinking. Some Claude models support an extended thinking feature, which will output the st...

19. [AIMessage not allowed as structured_output · Issue #30885 · langchain-ai/langchain](https://github.com/langchain-ai/langchain/issues/30885) - Checked other resources I added a very descriptive title to this issue. I used the GitHub search to ...

20. [thinking | langchain_anthropic - LangChain Reference](https://reference.langchain.com/python/langchain-anthropic/chat_models/ChatAnthropic/thinking) - budget_tokens is removed on Opus 4.7 — use {"type": "adaptive"} with output_config.effort to control...

21. [with_structured_output | langchain_anthropic - LangChain Reference](https://reference.langchain.com/python/langchain-anthropic/chat_models/ChatAnthropic/with_structured_output) - The output schema. Can be passed in as: An Anthropic tool schema,; An OpenAI function/tool schema,; ...

22. [LangChain - Changelog | Off-the-shelf online evaluator prompts to](https://changelog.langchain.com/announcements/off-the-shelf-online-evaluator-prompts-to-catch-bad-retrieval-and-hallucinations-for-rag) - LangSmith’s online evaluator (LLM-as-judge) automatically runs on production traces with a customiza...

23. [How to define an LLM-as-a-judge evaluator - Docs by LangChain](https://docs.langchain.com/langsmith/llm-as-judge)

24. [upload_examples_multipart | langsmith](https://reference.langchain.com/python/langsmith/client/Client/upload_examples_multipart) - Python API reference for client.Client.upload_examples_multipart in langsmith. Part of the LangChain...

