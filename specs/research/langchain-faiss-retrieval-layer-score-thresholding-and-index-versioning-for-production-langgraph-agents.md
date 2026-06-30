# LangChain + FAISS Retrieval Layer: Score Thresholding and Index Versioning for Production LangGraph Agents

## Executive Summary

This reference covers two production concerns for a LangChain + FAISS retrieval layer used as a grounding authority for a LangGraph judge node: (1) meaningful score thresholding that can signal "no relevant standard matched" rather than always returning a fixed top-k, and (2) reproducible index build and versioning for stable evaluation. Both topics require navigating active quirks in the FAISS integration—particularly a well-documented distance-vs-similarity sign inversion and a double-filtering bug in the `similarity_score_threshold` retriever—which are flagged explicitly throughout.

***

## Part 1: Score Thresholding

### 1.1 The Distance Metric Pitfall: L2 vs. Cosine vs. Inner Product

**⚠️ Critical pitfall — flag before writing any threshold logic.**

LangChain's `FAISS` class uses `IndexFlatL2` (squared Euclidean distance) by default. For `DistanceStrategy.MAX_INNER_PRODUCT` it switches to `IndexFlatIP`. The `DistanceStrategy.COSINE` enum value is defined but—critically—**it does not change the underlying index type**; the LangChain `__from` constructor only branches on `MAX_INNER_PRODUCT`, so passing `distance_strategy="COSINE"` without `normalize_L2=True` and `distance_strategy=DistanceStrategy.MAX_INNER_PRODUCT` silently falls back to `IndexFlatL2`.[^1][^2][^3][^4]

The score semantics differ by metric:

| `distance_strategy` | FAISS index | Raw score returned by `similarity_search_with_score` | Higher score = ? |
|---|---|---|---|
| `EUCLIDEAN_DISTANCE` (default) | `IndexFlatL2` | L2 squared distance | **less** similar |
| `MAX_INNER_PRODUCT` | `IndexFlatIP` | inner product / dot product | **more** similar |
| `COSINE` (with normalization) | `IndexFlatIP` + L2-normalized vectors | cosine similarity ≈ inner product | **more** similar |

This sign inversion is the single most common source of broken thresholds. `similarity_search_with_score` returns raw FAISS distances—**not** normalized similarity scores—so a threshold of `0.8` means opposite things depending on the metric in use.[^5][^6][^7]

### 1.2 Normalization: Making L2 Distance Threshold-Friendly

The cleanest path to a bounded, interpretable threshold is to **normalize all embedding vectors to unit L2 norm before insertion**, which converts `IndexFlatL2` distances into cosine-equivalent values:[^8]

\[ \|a - b\|_2^2 = 2(1 - \cos(a, b)) \]

With unit-normalized vectors, the raw L2 distance output of `similarity_search_with_score` is bounded in \([0, 4]\) (0 = identical, 2 = orthogonal, 4 = opposite). This makes threshold reasoning much more stable than working with unnormalized distances, which can exceed `sqrt(2)` and cause the base class `_euclidean_relevance_score_fn` (which assumes distances in `[0, sqrt(2)]`) to return negative scores.[^9][^8]

**Recommended configuration for cosine-equivalent scoring with IndexFlatL2:**

```python
from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_huggingface import HuggingFaceEmbeddings  # or langchain_openai

embeddings = HuggingFaceEmbeddings(
    model_name="BAAI/bge-large-en-v1.5",
    encode_kwargs={"normalize_embeddings": True},  # unit-normalize at encode time
)

# Build index — normalize_L2=True applies faiss.normalize_L2() at add time too
vs = FAISS.from_documents(
    docs,
    embeddings,
    distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE,  # stays on IndexFlatL2
    normalize_L2=True,
)
```

> **⚠️ Inferred warning:** The interaction between `normalize_L2=True` and `distance_strategy=DistanceStrategy.MAX_INNER_PRODUCT` produces a `UserWarning: Normalizing L2 is not applicable for metric type: MAX_INNER_PRODUCT`. Do not combine them. Normalize the embeddings upstream (in `encode_kwargs`) and use `IndexFlatL2` if cosine semantics are required.[^10]

### 1.3 `similarity_search_with_score`: Raw Distance API

`FAISS.similarity_search_with_score(query, k=4, ...)` returns `List[Tuple[Document, float]]` where the float is the **raw FAISS index score**. For `IndexFlatL2` with normalized vectors, lower = more similar; for `IndexFlatIP`, higher = more similar. You can pass `score_threshold` as a kwarg directly to this method—it is forwarded into `similarity_search_with_score_by_vector`:[^11]

```python
# score_threshold here uses RAW distance semantics (lower = more similar for L2)
results: list[tuple[Document, float]] = vs.similarity_search_with_score(
    query,
    k=20,           # fetch up to 20 candidates
    score_threshold=0.4,  # with normalize_L2=True, L2 dist <= 0.4 ≈ cosine sim >= 0.8
)
```

The internal filtering logic in `similarity_search_with_score_by_vector` uses `operator.le` for L2 (keep docs where `score <= threshold`) and `operator.ge` for `MAX_INNER_PRODUCT` / `JACCARD` (keep docs where `score >= threshold`). **This is the raw-distance filtering path** — no `relevance_score_fn` transform is applied here.[^12][^11]

### 1.4 `similarity_search_with_relevance_scores`: Normalized  API[^13]

`VectorStore.similarity_search_with_relevance_scores` (defined in `langchain-core`) applies a `_relevance_score_fn` transform to map raw distances onto `[0, 1]` where 1 = most similar. For FAISS with `EUCLIDEAN_DISTANCE`, the selected function is `_euclidean_relevance_score_fn`:[^14]

```python
# From langchain_core.vectorstores.VectorStore (base class)
@staticmethod
def _euclidean_relevance_score_fn(distance: float) -> float:
    return 1.0 - distance / math.sqrt(2)

@staticmethod
def _cosine_relevance_score_fn(distance: float) -> float:
    return 1.0 - distance  # assumes distance IS (1 - cosine_sim)
```

The Euclidean fn assumes embeddings are L2-normalized (distances in `[0, sqrt(2)]`). If embeddings are **not** normalized this formula yields values outside `[0, 1]`—including negative scores for very dissimilar docs. This is the documented caveat in the source.[^9]

You can override the relevance function at construction time:

```python
vs = FAISS(
    embedding_function=embeddings,
    index=index,
    docstore=docstore,
    index_to_docstore_id={},
    relevance_score_fn=lambda raw_l2: 1.0 - raw_l2 / 2.0,  # for normalized vecs, range [0,2]
)
```

`override_relevance_score_fn` is stored and takes priority over the default fn selection.[^11]

### 1.5 ⚠️ The Double-Filtering Bug in `similarity_score_threshold` Retriever

This is an **active bug** tracked in GitHub issue #21419. When using the retriever with `search_type="similarity_score_threshold"`, filtering happens **twice**:[^12]

1. First inside `FAISS._similarity_search_with_score_by_vector` using raw distance (`score_threshold` applied to pre-transform scores, with the `le`/`ge` inversion per metric).
2. Then again inside the base class `VectorStore.similarity_search_with_relevance_scores`, which re-applies the threshold after the `relevance_score_fn` transform.

This means the threshold semantics are inconsistent across the two passes—pass 1 uses raw distance semantics, pass 2 uses `[0, 1]` relevance semantics. The result is that the effective filter can be either too strict or too loose depending on embedding scale. A Japanese-language deep-dive noted this is "quite suspicious" and recommends avoiding `similarity_score_threshold` on FAISS in favor of calling `similarity_search_with_score` directly and filtering manually.[^15][^12]

**Conclusion from the research:** For production judge grounding with FAISS specifically, **use `similarity_search_with_relevance_scores` with a custom `relevance_score_fn` and filter the output list manually**, rather than relying on the retriever-level `similarity_score_threshold` kwarg.

### 1.6 Retriever API: `as_retriever` with `search_type`

The three `search_type` values available on `as_retriever` are:[^15]

| `search_type` | Underlying method | Score semantics |
|---|---|---|
| `"similarity"` | `similarity_search()` | No scores returned to caller |
| `"similarity_score_threshold"` | `similarity_search_with_relevance_scores()` | [^13], subject to double-filter bug |
| `"mmr"` | `max_marginal_relevance_search()` | No scores returned to caller |

For the judge grounding use case, the retriever abstraction loses score access. Bypass it:

```python
retriever = vs.as_retriever(
    search_type="similarity_score_threshold",
    search_kwargs={"score_threshold": 0.75, "k": 10},
)
# BUT: subject to double-filter bug for FAISS; prefer direct call below
```

### 1.7 Recommended Pattern: "No Standards Matched" Signal

The following pattern avoids the double-filter bug, uses normalized scores, and produces a structured grounding result suitable for a LangGraph judge node. It uses `similarity_search_with_relevance_scores` directly with a custom `relevance_score_fn` and does not force a fixed top-k return.

```python
import math
from dataclasses import dataclass, field
from typing import Optional

from langchain_community.vectorstores import FAISS
from langchain_community.vectorstores.utils import DistanceStrategy
from langchain_huggingface import HuggingFaceEmbeddings
from langchain_core.documents import Document

# --- Index construction (see Part 2 for versioning) ---
embeddings = HuggingFaceEmbeddings(
    model_name="BAAI/bge-large-en-v1.5",
    encode_kwargs={"normalize_embeddings": True},
)

# Custom relevance fn: normalized L2 distances in [0,2] -> similarity in [0,1]
# For unit-normalized vecs: cos_sim = 1 - (l2_dist^2 / 2), approx 1 - l2_dist/2
def cosine_from_normalized_l2(raw_l2: float) -> float:
    return max(0.0, 1.0 - (raw_l2 ** 2) / 2.0)

vs = FAISS.load_local(
    "standards_index_v3",
    embeddings,
    allow_dangerous_deserialization=True,
    distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE,
    normalize_L2=True,
)
# Inject override relevance fn post-load (constructor arg not available via load_local)
vs.override_relevance_score_fn = cosine_from_normalized_l2


# --- Grounding result dataclass for the judge ---
@dataclass
class GroundingResult:
    query: str
    matched: bool
    documents: list[tuple[Document, float]] = field(default_factory=list)
    best_score: Optional[float] = None
    signal: str = "no_standards_matched"  # or "standards_matched"


RELEVANCE_THRESHOLD = 0.75   # tune per domain; 0.75 ≈ cosine sim >= 0.75
MAX_CANDIDATES = 10           # fetch window before threshold filter
MIN_RESULTS = 1               # if below this, signal no-match


def retrieve_with_threshold(query: str, vs: FAISS) -> GroundingResult:
    """
    Returns GroundingResult. If no document exceeds RELEVANCE_THRESHOLD,
    matched=False and signal="no_standards_matched" — judge should abstain.
    """
    # similarity_search_with_relevance_scores returns [(doc, relevance_float in [0,1])]
    # sorted highest first
    candidates = vs.similarity_search_with_relevance_scores(query, k=MAX_CANDIDATES)

    # Manual threshold filter — bypasses double-filter bug
    above_threshold = [
        (doc, score) for doc, score in candidates if score >= RELEVANCE_THRESHOLD
    ]

    if len(above_threshold) < MIN_RESULTS:
        return GroundingResult(
            query=query,
            matched=False,
            documents=candidates[:3],     # expose top-3 for debug/logging
            best_score=candidates[^1] if candidates else None,
            signal="no_standards_matched",
        )

    return GroundingResult(
        query=query,
        matched=True,
        documents=above_threshold,
        best_score=above_threshold[^1],
        signal="standards_matched",
    )


# --- LangGraph node usage ---
from langgraph.graph import StateGraph
from typing import TypedDict

class JudgeState(TypedDict):
    query: str
    grounding: Optional[GroundingResult]
    verdict: Optional[str]

def retrieval_node(state: JudgeState) -> JudgeState:
    result = retrieve_with_threshold(state["query"], vs)
    return {**state, "grounding": result}

def judge_node(state: JudgeState) -> JudgeState:
    g = state["grounding"]
    if not g.matched:
        return {**state, "verdict": "ABSTAIN: no_standards_matched"}
    # ... pass g.documents to LLM judge
    return {**state, "verdict": "..."}
```

Key design choices:
- **No forced k=4**: `k=MAX_CANDIDATES` fetches a larger window; threshold determines actual return count.
- **Empty result is legitimate**: `matched=False` is a first-class output, not an error condition.
- **Score is visible**: `best_score` is logged, enabling LangSmith tracing and threshold calibration.
- **`override_relevance_score_fn` injection**: Addresses the fact that `load_local` does not accept `relevance_score_fn` as a constructor kwarg—the attribute must be set post-load.

> **⚠️ API flux:** `load_local`'s kwarg surface has changed across patch versions. As of `langchain-community` 0.3.x, `allow_dangerous_deserialization=True` is required and there is no documented support for passing `relevance_score_fn` to `load_local`. Setting `vs.override_relevance_score_fn` directly is community practice, not official API—verify against the installed version's source.[^16][^17]

***

## Part 2: Index Lifecycle and Versioning

### 2.1 Build Strategy: Runtime vs. Prebuilt-and-Committed

| Approach | Pros | Cons | Best for |
|---|---|---|---|
| **Build at runtime** | Always reflects latest source docs; no stale index | Non-deterministic if doc set drifts; re-embeds on every eval run; expensive | Development, CI smoke tests |
| **Prebuilt + committed** | Frozen snapshot; eval runs are bit-identical; cheap load | Index can drift from source docs; requires explicit versioning workflow | Stable eval baselines, production serving |
| **Prebuilt + registry** | Frozen snapshot; tracked in artifact store (S3, GCS, DVC); supports rollback | More infra overhead | Production eval pipelines with CI/CD |

For reproducible evaluation, the recommended approach is **prebuilt-and-committed** (or artifact-stored), with a versioned rebuild workflow triggered when source docs change.

### 2.2 `save_local` / `load_local`: Files and Security

`FAISS.save_local(folder_path, index_name="index")` writes two files:[^17][^11]

- `<index_name>.faiss` — the raw FAISS index (binary, portable)
- `<index_name>.pkl` — pickle of `(docstore, index_to_docstore_id)` (LangChain metadata)

```python
vs.save_local("standards_index_v3")
# Produces: standards_index_v3/index.faiss
#           standards_index_v3/index.pkl
```

Loading requires the explicit safety acknowledgment:[^18][^16]

```python
vs = FAISS.load_local(
    "standards_index_v3",
    embeddings,
    allow_dangerous_deserialization=True,   # required; validates that you trust the source
    distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE,
    normalize_L2=True,
)
```

The pickle warning exists because `index.pkl` can execute arbitrary code on deserialization. In a trusted-index pipeline (index built by your own CI, stored in a private artifact store), `allow_dangerous_deserialization=True` is appropriate. **Never set this when loading indexes from untrusted sources.**[^19]

> **⚠️ Security / alternative:** The community is actively exploring safer serialization. A 2026 forum proposal for `USearch` noted FAISS's pickle reliance as a known risk and proposed JSON-based docstore serialization. For production, consider storing the raw `.faiss` binary (portable) and the docstore separately as JSON, reconstructing the `FAISS` object manually.[^20]

### 2.3 Pinning: Embedding Model + Version = Index Identity

A FAISS index is **only valid for the exact embedding model and dimensionality it was built with**. Switching models, updating the model version, or changing `normalize_embeddings` produces silent query-time embedding mismatches with no runtime error. For reproducible evals, the index artifact must be co-versioned with:[^2][^13]

1. **Embedding model name and version** (e.g., `BAAI/bge-large-en-v1.5`, not just `bge-large`)
2. **`normalize_embeddings` flag** (True/False changes vector geometry)
3. **`distance_strategy` and `normalize_L2`** (affects index type and query normalization)
4. **Source document hash** (SHA of the input document corpus)

Encode this in a sidecar manifest committed alongside the index files:

```json
// standards_index_v3/index_manifest.json
{
  "index_version": "v3",
  "build_timestamp": "2026-06-15T09:00:00Z",
  "embedding_model": "BAAI/bge-large-en-v1.5",
  "normalize_embeddings": true,
  "distance_strategy": "EUCLIDEAN_DISTANCE",
  "normalize_L2": true,
  "source_corpus_sha256": "a3f91bc...",
  "num_documents": 847,
  "langchain_community_version": "0.3.x",
  "faiss_cpu_version": "1.8.x"
}
```

At eval time, validate this manifest before loading:

```python
import json, hashlib, os

def load_verified_index(index_dir: str, embeddings, expected_manifest: dict) -> FAISS:
    manifest_path = os.path.join(index_dir, "index_manifest.json")
    with open(manifest_path) as f:
        manifest = json.load(f)

    # Fail fast if embedding model or normalization config has drifted
    assert manifest["embedding_model"] == expected_manifest["embedding_model"], \
        f"Embedding model mismatch: {manifest['embedding_model']}"
    assert manifest["normalize_embeddings"] == expected_manifest["normalize_embeddings"], \
        "Normalization flag mismatch"

    vs = FAISS.load_local(
        index_dir,
        embeddings,
        allow_dangerous_deserialization=True,
        distance_strategy=DistanceStrategy.EUCLIDEAN_DISTANCE,
        normalize_L2=manifest["normalize_L2"],
    )
    vs.override_relevance_score_fn = cosine_from_normalized_l2
    return vs
```

### 2.4 LangChain Indexing API: Hash-Based Drift Detection

For detecting and handling index drift when source docs change, the `langchain-core` indexing API (available in `langchain-core >= 0.3.10`) provides `SQLRecordManager` + `index()` with hash-based tracking:[^21][^22]

```python
from langchain_core.indexing import index
from langchain.indexes import SQLRecordManager

record_manager = SQLRecordManager(
    namespace="standards/bge-large-v1.5",
    db_url="sqlite:///record_manager.db",
)
record_manager.create_schema()

result = index(
    docs,                          # current full source doc set
    record_manager,
    vs,
    cleanup="full",                # deletes docs no longer in source
    source_id_key="source",        # metadata field identifying source doc
    key_encoder="blake2b",         # more collision-resistant than default sha1
    force_update=False,            # set True to re-embed all when model changes
)
print(result)  # {num_added, num_updated, num_skipped, num_deleted}
```

Cleanup mode semantics:[^23][^21]

| Mode | De-dupes | Cleans deleted sources | Cleans mutated docs | Notes |
|---|---|---|---|---|
| `None` | ✅ | ❌ | ❌ | Manual cleanup only |
| `incremental` | ✅ | ❌ | ✅ (continuous) | Does not remove docs whose source was deleted |
| `full` | ✅ | ✅ | ✅ (end of run) | Requires full corpus on each run |
| `scoped_full` | ✅ | Partial (scoped to seen source IDs) | ✅ | Added in `langchain-core` 0.3.25; useful for partial re-index[^21] |

> **Important constraint:** The indexing API requires the vector store to support `add_documents(ids=...)` and `delete(ids=...)`. FAISS supports both. However, **do not mix the indexing API with manually built indexes**—the record manager will not know about pre-existing vectors and will treat them as unknown.[^23]

When the **embedding model changes**, set `force_update=True` to force re-embedding of all documents even if their content hash is unchanged.[^22]

### 2.5 Handling Index Drift: Detection and Response

The recommended lifecycle for stable eval baselines is:

```
Source docs (versioned in git/S3)
    │
    ▼
[Build trigger: hash of source corpus changed]
    │
    ▼
Rebuild script:
  1. Load source docs
  2. Run index() with cleanup="full" to sync FAISS + record manager
  3. Hash output .faiss + .pkl files
  4. Write index_manifest.json (embed model, source hash, timestamp)
  5. Save index to artifact store with version tag (e.g., v4)
    │
    ▼
Eval pipeline:
  1. Fetch index artifact by tag
  2. Validate index_manifest.json
  3. Run evals — index is frozen for run duration
```

A minimal drift-detection function for CI:

```python
import hashlib, os

def hash_corpus(doc_paths: list[str]) -> str:
    """Stable SHA-256 of sorted doc contents."""
    h = hashlib.sha256()
    for path in sorted(doc_paths):
        with open(path, "rb") as f:
            h.update(f.read())
    return h.hexdigest()

def index_needs_rebuild(manifest_path: str, current_corpus_hash: str) -> bool:
    if not os.path.exists(manifest_path):
        return True
    with open(manifest_path) as f:
        manifest = json.load(f)
    return manifest.get("source_corpus_sha256") != current_corpus_hash
```

> **⚠️ Incremental mode caveat:** `cleanup="incremental"` does **not** remove documents whose source file was deleted from the corpus. For a standards corpus used as a sole grounding authority, this is dangerous—stale or withdrawn standards could remain retrievable. Use `cleanup="full"` with the complete corpus on each rebuild, or add a manual deletion pass for removed sources.[^24][^23]

***

## Distance Metric and Score Semantics: Consolidated Reference Table

| Config | `similarity_search_with_score` returns | Higher score = | `_relevance_score_fn` maps to [^13] | Threshold direction |
|---|---|---|---|---|
| Default (`IndexFlatL2`, no normalization) | L2 squared distance, unbounded | less similar | `1 - d/sqrt(2)` (breaks if d > sqrt(2)) | `score <= threshold` |
| `normalize_L2=True` + L2 | L2 distance in [^15] | less similar | `1 - d/sqrt(2)` (safe, max d ≈ 1.414) | `score <= threshold` |
| `MAX_INNER_PRODUCT` | Inner product | more similar | `(1 + d) / 2` | `score >= threshold` |
| `MAX_INNER_PRODUCT` + normalized vecs | Cosine similarity in [-1, 1] | more similar | `(1 + d) / 2` → [^13] | `score >= threshold` |

The `_euclidean_relevance_score_fn` formula `1.0 - distance / math.sqrt(2)` assumes embeddings are already unit-normalized and distances are bounded by `sqrt(2)` ≈ 1.414. If this assumption is violated (non-normalized embeddings, large distance), the function returns negative relevance scores, making `score_threshold` meaningless.[^9]

***

## Recommendations Summary

### Thresholding
1. **Normalize embeddings upstream** (`encode_kwargs={"normalize_embeddings": True}`) and use `IndexFlatL2` with `normalize_L2=True`. This makes L2 distances cosine-equivalent and bounded in `[0, 2]`.[^8]
2. **Do not use `similarity_score_threshold` retriever with FAISS** without auditing the double-filter bug. Call `similarity_search_with_relevance_scores` directly and filter the returned list manually.[^15][^12]
3. **Inject a custom `relevance_score_fn`** matched to your normalization setup, so the  relevance values are geometrically meaningful for your threshold.[^13]
4. **Return `matched=False` explicitly** when no document clears the threshold. Treat this as a legitimate "no grounding" signal, not a retrieval failure—force the judge to abstain rather than hallucinate.
5. **Calibrate threshold empirically** against your domain's query distribution; the same embedding model may produce very different score distributions depending on domain vocabulary.[^13]

### Index Versioning
1. **Prebuilt index for eval** — commit or artifact-store frozen index snapshots, never build at eval-run time.
2. **Co-version index with embedding model** via a sidecar `index_manifest.json`—include model name, version, normalization flags, and source corpus hash.[^22]
3. **Use `cleanup="full"` with the indexing API** for standards corpora to ensure retired/deleted standards are removed; avoid `cleanup="incremental"` for this use case.[^23]
4. **Set `force_update=True`** in the indexing API call whenever the embedding model is upgraded to re-embed all documents.[^22]
5. **Validate manifest at load time** in eval pipelines—fail fast if model or normalization config has drifted from what the index was built with.
6. **`allow_dangerous_deserialization=True`** is required for `load_local`; mitigate by keeping index artifacts in a private, integrity-checked store and verifying file hashes before loading.[^16]

---

## References

1. [【langchain】FAISSの距離尺度をコサイン類似度にしたい場合は ...](https://qiita.com/shimajiroxyz/items/705aca029ba1bc395df6) - 概要 langchainの埋め込み類似度計算を行うクラスの一つであるFAISSでは、デフォルトの距離尺度がL2となっています。距離尺度をコサイン類似度にする方法がよくわからなかったので調べました。結論...

2. [FAISS returns same score after I changed distance_strategy from Eucledian to Cosine · langchain-ai langchain · Discussion #16538](https://github.com/langchain-ai/langchain/discussions/16538) - Checked other resources I added a very descriptive title to this question. I searched the LangChain ...

3. [What is the default Faiss index used when `FAISS.load_local(db_name, embeddings)` is used as a retriever? · langchain-ai langchain · Discussion #14421](https://github.com/langchain-ai/langchain/discussions/14421) - What is the default Faiss index used when FAISS.load_local(db_name, embeddings) is used as a retriev...

4. [langchain_community.vectorstores.utils — LangChain ...](https://python.langchain.com/api_reference/_modules/langchain_community/vectorstores/utils.html)

5. [Wrong implementation of score_threshold in Faiss vectorstore #6526](https://github.com/langchain-ai/langchain/issues/6526) - In the similarity_search, the score returned from index is either L2 or inner production, basically ...

6. [langchain.vectorstores.faiss.](https://sj-langchain.readthedocs.io/en/latest/vectorstores/langchain.vectorstores.faiss.FAISS.html) - Return docs and relevance scores in the range [0, 1]. similarity_search_with_score (query[, k, ...])...

7. [Faiss Document search Score for relevant and irrelevant queries issue. · langchain-ai langchain · Discussion #8626](https://github.com/langchain-ai/langchain/discussions/8626) - I developed a chat app using faiss document store to find similar documents for a query. It retrieve...

8. [Heuristic:Avdvg InjectGuard Embedding Normalization Cosine ...](https://leeroopedia.com/index.php/Heuristic:Avdvg_InjectGuard_Embedding_Normalization_Cosine_Equivalence)

9. [Do relevance_score_fn work as their are supposted to? · langchain-ai/langchain · Discussion #22101](https://github.com/langchain-ai/langchain/discussions/22101) - Checked other resources I added a very descriptive title to this question. I searched the LangChain ...

10. [更换Faiss使用距离度量方式为余弦相似度 · Issue #3610 · chatchat-space/Langchain-Chatchat](https://github.com/chatchat-space/Langchain-Chatchat/issues/3610) - 问题描述 / Problem Description 尝试更换Faiss使用距离度量方式为余弦相似度, 但是报错 复现问题的步骤 / Steps to Reproduce 在"Langchain-Ch...

11. [Source code for langchain_community.vectorstores.faiss](https://reference.langchain.com/v0.3/python/_modules/langchain_community/vectorstores/faiss.html)

12. [FAISS score filtering is done twice with and without applied relevance_fn · Issue #21419 · langchain-ai/langchain](https://github.com/langchain-ai/langchain/issues/21419) - Checked other resources I added a very descriptive title to this issue. I searched the LangChain doc...

13. [Setting similarity score threshold for FAISS retriever in LangChain](https://community.latenode.com/t/setting-similarity-score-threshold-for-faiss-retriever-in-langchain/37940) - You can use similarity_score_threshold with FAISS by calling the vectorstore's similarity_search_wit...

14. [similarity_search_with_relevanc...](https://reference.langchain.com/python/langchain-core/vectorstores/base/VectorStore/similarity_search_with_relevance_scores) - Should include score_threshold , an optional floating point value between 0 to 1 to filter the resul...

15. [【LangChain】のRAGの類似度計算の詳細を確認したら色々変 ...](https://zenn.dev/oroshi/articles/langchain-retriever-relevance)

16. [The de-serialization relies loading a pickle file](https://stackoverflow.com/questions/78120202/the-de-serialization-relies-loading-a-pickle-file) - I got this error loading embeddings with FAISS: The de-serialization relies loading a pickle file. P...

17. [LangChainのFAISS.load_localとは｜検索インデックスを再 ...](https://tsukiusagi.biz/faiss_load_local/) - FAISS？ 検索するときに使うもの FAISS.load_local() とは LangChainの検索機能を“復元”するお助け関数 LangChainで「保存しといた検索データ」使いたいときに、復

18. [FAISS.load_local is so slow : r/LangChain - Reddit](https://www.reddit.com/r/LangChain/comments/1bpqoiz/faissload_local_is_so_slow/) - I am trying to run FAISS.load_local after a .save_local on a 60k pdf pickle file in order to not rep...

19. [allow_dangerous_deserialization | langchain_community](https://reference.langchain.com/python/langchain-community/llms/self_hosted/SelfHostedPipeline/allow_dangerous_deserialization)

20. [Add save_local and load_local to USearch VectorStore ...](https://forum.langchain.com/t/proposal-add-save-local-and-load-local-to-usearch-vectorstore-feature-parity-with-faiss/3513) - Hi team! 👋 Currently, the USearch vector store in langchain-community operates strictly in-memory. T...

21. [index#](https://reference.langchain.com/v0.3/python/core/indexing/langchain_core.indexing.api.index.html)

22. [index | langchain_core - LangChain Reference](https://reference.langchain.com/python/langchain-core/indexing/api/index) - False Force update documents even if they are present in the record manager. Useful if you are re-in...

23. [langchainjs/docs/core_docs/docs/how_to/indexing.mdx at main · langchain-ai/langchainjs](https://github.com/langchain-ai/langchainjs/blob/main/docs/core_docs/docs/how_to/indexing.mdx) - 🦜🔗 Build context-aware reasoning applications 🦜🔗. Contribute to langchain-ai/langchainjs development...

24. [Record_Manager vectorStore - LangChain Forum](https://forum.langchain.com/t/record-manager-vectorstore/1610) - I’m trying to use LangChain’s record_manager together with the indexing API to keep my FAISS vector ...

