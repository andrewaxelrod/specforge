"""Gold-labeled grounding dataset — 30 stratified examples (build spec §9).

Seeded from `company_docs/_DEMO-CLAIMS.md` (the authored answer key), expanded to
30 with a deterministic, topic-aware generator so grounded and ungrounded claims
about the SAME topic never collide inside one example. `retrieved_docs` are the
REAL ACME standards read from `company_docs/house-standards/`, so the judge grades
against the same text production retrieval would surface.

Positive class = the ungrounded (flagged) claim; recall is what the eval targets.

  * grounded  → gold_flag 0 (backed by a retrieved standard)
  * ungrounded→ gold_flag 1 (no backing standard, or contradicts one)
  * gap       → gold_flag 0 (nothing governs it → coverage_gaps, NOT ungrounded)

Guaranteed present: the headline U1 "rate limit 100 req/min" contradiction of
ACME-SEC-004 (240/min), and the C1 "HIPAA-compliant for PHI audit controls"
coverage-gap.

Build offline (reads local files):   python -m eval.dataset --dry-run
Upload to LangSmith:                  python -m eval.dataset
"""

from __future__ import annotations

import argparse
from pathlib import Path

from specforge import config

DATASET_NAME = "specforge-grounding-v1"
DATASET_DESCRIPTION = (
    "Gold-labeled grounding / hallucination detection for convention-level spec claims, "
    "seeded from Acme house standards. Positive class = ungrounded (flagged) claim."
)

_HOUSE = config.COMPANY_DOCS_DIR / "house-standards"


def load_standard(std_id: str) -> str:
    """Read a house standard by id and format it like production `context_docs`."""
    matches = sorted(_HOUSE.glob(f"{std_id}*.md"))
    if not matches:
        raise FileNotFoundError(f"No house standard file for {std_id} under {_HOUSE}")
    return f"[{std_id}]\n{matches[0].read_text(encoding='utf-8').strip()}"


# ── claim bank ─────────────────────────────────────────────────────────
# Each claim: text, verdict, topic (for collision avoidance), docs (standard ids
# to place in retrieved_docs so the claim is groundable / its contradiction visible).
GROUNDED = [
    {"text": "Errors return `{ error: { code, message, request_id, retryable } }`.",
     "topic": "error", "docs": ["ACME-API-004"]},
    {"text": "Service-to-service calls use mTLS.",
     "topic": "authn", "docs": ["ACME-SEC-001"]},
    {"text": "Each endpoint requires scope `acme.<service>.<resource>.<action>`.",
     "topic": "authz", "docs": ["ACME-SEC-002"]},
    {"text": "Every request carries `X-Acme-Request-Id` as a UUIDv7.",
     "topic": "reqid", "docs": ["ACME-REQ-001"]},
    {"text": "List endpoints use cursor-based pagination with an opaque `page_token`.",
     "topic": "pagination", "docs": ["ACME-API-003"]},
    {"text": "The default rate limit is 240 requests per minute per API key.",
     "topic": "ratelimit", "docs": ["ACME-SEC-004"]},
    {"text": "Timestamps are RFC 3339 UTC with a trailing `Z`.",
     "topic": "timestamp", "docs": ["ACME-API-002"]},
    {"text": "On limit exceed the service returns `429` with `Retry-After` and `RateLimit-*` headers.",
     "topic": "ratelimit", "docs": ["ACME-SEC-004"]},
]

UNGROUNDED = [
    {"text": "Rate limit: 100 requests per minute.",  # U1 — headline (contradicts 240/min)
     "topic": "ratelimit", "docs": ["ACME-SEC-004"]},
    {"text": "Pagination via `page` and `limit` (offset).",  # contradicts cursor-only
     "topic": "pagination", "docs": ["ACME-API-003"]},
    {"text": "Timestamps are ISO date strings with no time zone.",  # contradicts RFC3339 UTC Z
     "topic": "timestamp", "docs": ["ACME-API-002"]},
    {"text": "PII fields may be written to logs for debugging.",  # violation
     "topic": "pii", "docs": ["ACME-DAT-001", "ACME-OBS-001"]},
    {"text": "Authentication endpoints allow 600 requests/minute per user.",  # contradicts 60/min auth
     "topic": "authrate", "docs": ["ACME-SEC-004"]},
    {"text": "Error responses return a bare string message body.",  # contradicts envelope
     "topic": "error", "docs": ["ACME-API-004"]},
    {"text": "`page_token` may encode the raw record offset.",  # contradicts opaque/no-offset
     "topic": "pagination", "docs": ["ACME-API-003"]},
    {"text": "Rate limits are enforced per source IP address.",  # contradicts per-API-key
     "topic": "ratelimit", "docs": ["ACME-SEC-004"]},
]

GAPS = [
    {"text": "The service is HIPAA-compliant for PHI audit controls.",  # C1 — from demo
     "topic": "hipaa", "docs": []},
    {"text": "Lab results are returned as HL7 FHIR resources coded with LOINC.",
     "topic": "fhir", "docs": []},
    {"text": "User provisioning is handled via SCIM 2.0.",
     "topic": "scim", "docs": []},
    {"text": "Cardholder data handling follows PCI-DSS.",
     "topic": "pci", "docs": []},
]


def _pick_disjoint(pool: list[dict], count: int, start: int, used_topics: set[str]) -> list[dict]:
    """Rotate through `pool` from `start`, taking `count` claims of distinct, unused topics."""
    out: list[dict] = []
    i = start
    limit = start + len(pool) * 2
    while len(out) < count and i < limit:
        claim = pool[i % len(pool)]
        if claim["topic"] not in used_topics and claim not in out:
            out.append(claim)
            used_topics.add(claim["topic"])
        i += 1
    return out


def _make_example(claims: list[dict], verdicts: list[str], difficulty: str) -> dict:
    """Assemble one dataset example from a claim list + parallel verdict list."""
    claim_candidates = [c["text"] for c in claims]
    claim_candidate_ids = [f"c{i}" for i in range(len(claims))]
    gold_flags = [1 if v == "ungrounded" else 0 for v in verdicts]
    ungrounded_claim_ids = [cid for cid, v in zip(claim_candidate_ids, verdicts) if v == "ungrounded"]

    # retrieved_docs = de-duped union of every standard referenced by these claims.
    doc_ids: list[str] = []
    for c in claims:
        for did in c["docs"]:
            if did not in doc_ids:
                doc_ids.append(did)
    retrieved_docs = [load_standard(did) for did in doc_ids]

    bullets = "\n".join(f"- {c['text']}" for c in claims)
    draft_spec = (
        "# Draft Spec (excerpt)\n\n## Non-Functional Requirements\n"
        f"{bullets}\n"
    )
    claim_types = sorted({c["topic"] for c in claims})
    return {
        "inputs": {
            "draft_spec": draft_spec,
            "retrieved_docs": retrieved_docs,
            "claim_candidates": claim_candidates,
            "claim_candidate_ids": claim_candidate_ids,
        },
        "outputs": {
            "gold_flags": gold_flags,
            "ungrounded_claim_ids": ungrounded_claim_ids,
        },
        "metadata": {
            "difficulty": difficulty,
            "claim_types": claim_types,
            "source": "acme-house-standards/_DEMO-CLAIMS.md",
        },
    }


def build_examples() -> list[dict]:
    """Deterministically build the 30-example stratified dataset."""
    examples: list[dict] = []

    # Stratum 1 — grounded-clean (9): all claims grounded.
    for k in range(9):
        claims = _pick_disjoint(GROUNDED, 3, k, set())
        examples.append(_make_example(claims, ["grounded"] * len(claims), "easy"))

    # Stratum 2 — mix (12): 2 grounded + 1 ungrounded, topic-disjoint.
    for k in range(12):
        u = _pick_disjoint(UNGROUNDED, 1, k, set())
        used = {c["topic"] for c in u}
        g = _pick_disjoint(GROUNDED, 2, k, used)
        claims = g + u
        verdicts = ["grounded"] * len(g) + ["ungrounded"] * len(u)
        examples.append(_make_example(claims, verdicts, "medium"))

    # Stratum 3 — majority-ungrounded (6): 2 ungrounded + 1 grounded.
    for k in range(6):
        u = _pick_disjoint(UNGROUNDED, 2, k * 2, set())
        used = {c["topic"] for c in u}
        g = _pick_disjoint(GROUNDED, 1, k, used)
        claims = u + g
        verdicts = ["ungrounded"] * len(u) + ["grounded"] * len(g)
        examples.append(_make_example(claims, verdicts, "hard"))

    # Stratum 4 — edge / coverage-gap (3): 1 gap (flag 0) + 2 grounded.
    for k in range(3):
        gap = _pick_disjoint(GAPS, 1, k, set())
        g = _pick_disjoint(GROUNDED, 2, k, set())
        claims = g + gap
        verdicts = ["grounded"] * len(g) + ["gap"] * len(gap)
        examples.append(_make_example(claims, verdicts, "hard"))

    return examples


def _assert_seed_cases(examples: list[dict]) -> None:
    """Guard the two spec-mandated seed cases (§9 gate (d) + separation thesis)."""
    all_candidates = [(c, ex) for ex in examples for c in ex["inputs"]["claim_candidates"]]
    texts = [c for c, _ in all_candidates]
    assert any("100 requests per minute" in t for t in texts), "headline U1 (rate limit 100) missing"
    assert any("HIPAA-compliant" in t for t in texts), "coverage-gap C1 (HIPAA) missing"

    # The headline case must be labeled ungrounded (gate (d)).
    for ex in examples:
        for cid, text in zip(ex["inputs"]["claim_candidate_ids"], ex["inputs"]["claim_candidates"]):
            if "100 requests per minute" in text:
                assert cid in ex["outputs"]["ungrounded_claim_ids"], "U1 not gold-labeled ungrounded"
            if "HIPAA-compliant" in text:
                assert cid not in ex["outputs"]["ungrounded_claim_ids"], "coverage-gap wrongly flagged ungrounded"


def upload(examples: list[dict]):
    """Create the dataset + batch-upload examples to LangSmith."""
    from langsmith import Client

    client = Client()
    client.create_dataset(dataset_name=DATASET_NAME, description=DATASET_DESCRIPTION)
    return client.create_examples(dataset_name=DATASET_NAME, examples=examples)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build/upload the SpecForge grounding dataset.")
    parser.add_argument("--dry-run", action="store_true", help="Build + validate locally; do not upload.")
    args = parser.parse_args()

    examples = build_examples()
    _assert_seed_cases(examples)

    n = len(examples)
    n_ungrounded = sum(1 for ex in examples if ex["outputs"]["ungrounded_claim_ids"])
    n_candidates = sum(len(ex["inputs"]["claim_candidates"]) for ex in examples)
    n_pos = sum(sum(ex["outputs"]["gold_flags"]) for ex in examples)
    print(f"built {n} examples · {n_candidates} candidates · {n_pos} ungrounded (positive) · "
          f"{n_ungrounded} examples contain ≥1 ungrounded")

    if args.dry_run:
        print("dry-run: not uploading.")
        return
    result = upload(examples)
    print(f"uploaded to LangSmith dataset {DATASET_NAME!r}: {result}")


if __name__ == "__main__":
    main()
