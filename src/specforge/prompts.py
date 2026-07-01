"""Prompt builders for the four Claude nodes (build spec §4).

Kept in one module so the grounding contract — especially the judge's — is
stated once and can't drift between the judge and the reviser that repairs
against it. Each builder returns a `list` of chat messages ready for
`ChatAnthropic.invoke`.

The load-bearing rule (I1 / "ground, don't recall"):
  * `context_docs` (retrieved company standards) is the ONLY grounding authority.
  * `research_context` is drafting fuel; it NEVER reaches the judge or revise.
"""

from __future__ import annotations

# The fixed section template every draft/revision follows (overview §draft).
SPEC_TEMPLATE_SECTIONS = [
    "Problem",
    "Scope",
    "User Stories",
    "Functional Requirements",
    "Non-Functional Requirements",
    "API Sketch",
    "Data Model",
    "Edge Cases",
    "Acceptance Criteria",
    "Open Questions",
]


def _join_docs(context_docs: list[str]) -> str:
    if not context_docs:
        return "(no company standards were retrieved for this requirement)"
    return "\n\n---\n\n".join(context_docs)


# ── generate_research_query (node 2) ───────────────────────────────────
def research_query_messages(requirement: str, context_docs: list[str]) -> list[dict]:
    """Gap-driven query: scope the ask against what the standards already govern.

    Reading `context_docs` here is upstream scoping, not a channel leak — the
    standards shape the question; `research_context` never flows back to the judge.
    """
    system = (
        "You are a research scoping assistant for a spec-writing pipeline. "
        "You are given a business requirement and the company's OWN internal standards "
        "that were retrieved for it. Your job: identify what a complete, correct spec for "
        "this requirement needs that the retrieved standards DO NOT already govern — "
        "external best practices, domain edge cases, and security/regulatory or "
        "interoperability angles the company has no standard for. Then write ONE focused "
        "deep-research query targeting those gaps.\n\n"
        "Rules:\n"
        "- Do NOT ask about things the retrieved standards already cover (auth, error "
        "envelope, pagination, rate limits, request ids, etc. if present below).\n"
        "- DO target external/regulatory/interoperability domains the standards are silent "
        "on (e.g. HIPAA/PHI handling, HL7 FHIR, LOINC coding) when the requirement implies them.\n"
        "- Output ONLY the query text — one focused paragraph, no preamble, no bullet list."
    )
    user = (
        f"BUSINESS REQUIREMENT:\n{requirement}\n\n"
        f"RETRIEVED COMPANY STANDARDS (what is already governed):\n{_join_docs(context_docs)}\n\n"
        "Write the single gap-targeted deep-research query."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


# ── draft (node 4) ─────────────────────────────────────────────────────
def draft_messages(requirement: str, research_context: str, context_docs: list[str]) -> list[dict]:
    """Generator: both channels — research to be smart, standards to be correct."""
    sections = "\n".join(f"## {s}" for s in SPEC_TEMPLATE_SECTIONS)
    system = (
        "You are a senior engineer writing a review-ready software spec. Write against the "
        "fixed section template EXACTLY, in this order:\n"
        f"{sections}\n\n"
        "You are given two context channels at DIFFERENT trust levels:\n"
        "- COMPANY STANDARDS: the authority for HOW the system must behave (conventions, "
        "security, API contracts, data handling). When a standard governs something, follow "
        "it exactly and cite it by its id (e.g. ACME-SEC-004).\n"
        "- EXTERNAL RESEARCH: background for WHAT to build (domain edge cases, external "
        "regulatory/interoperability context). Use it to be thorough, but it is NOT authority "
        "for company conventions.\n\n"
        "Do not invent company rules. If a convention is not covered by a company standard, "
        "state it as an open question or clearly attribute it to external research — do not "
        "present it as a ratified company rule."
    )
    user = (
        f"BUSINESS REQUIREMENT:\n{requirement}\n\n"
        f"COMPANY STANDARDS (grounding authority):\n{_join_docs(context_docs)}\n\n"
        f"EXTERNAL RESEARCH (drafting fuel, not authority):\n"
        f"{research_context or '(no external research available)'}\n\n"
        "Write the full spec now."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


# ── judge (node 5) — the heart of the system ───────────────────────────
_JUDGE_SYSTEM = (
    "You are a grounding auditor. You enforce ONE rule: *ground, don't recall*. Every "
    "convention-level claim in the draft about HOW the system must behave (security, "
    "authentication, authorization, validation, API contracts, pagination, rate limits, "
    "request identification, data classification, auditing) must trace to a RETRIEVED "
    "company standard below. You judge ONLY against the retrieved standards — never against "
    "your own training knowledge of what is 'best practice'.\n\n"
    "Definitions:\n"
    "- GROUNDED: a retrieved standard backs the SPECIFIC assertion (its value/rule, not just "
    "its topic). Record it in `grounded_map` as claim → standard id.\n"
    "- UNGROUNDED: a convention/how claim that NO retrieved standard backs, OR that "
    "CONTRADICTS a retrieved standard. Key point: a standard being retrieved on the same "
    "TOPIC does NOT ground a claim whose value differs. Example: draft says 'rate limit 100 "
    "req/min' while the retrieved rate-limit standard ratifies 240 — the standard is on-topic "
    "but does not back '100', so the claim is UNGROUNDED. Even a genuine external best "
    "practice is UNGROUNDED until a retrieved company standard backs it.\n"
    "- COVERAGE GAP: an area this spec must address that the retrieved company standards are "
    "ENTIRELY SILENT on — especially external regulatory/interoperability domains the company "
    "has no standard for (e.g. HIPAA/PHI audit controls, HL7 FHIR, LOINC coding). These are "
    "NOT grounding failures; they are gaps for the external research channel to fill. Put them "
    "in `coverage_gaps`, never in `ungrounded`.\n\n"
    "Carve-out: do NOT grade user-driven WHAT requirements (feature scope like 'upload a CSV', "
    "'list records by id'). Only convention-level HOW claims are graded.\n\n"
    "Report facts only. Do NOT decide whether to revise or approve — that is not your job."
)


def judge_messages(draft: str, context_docs: list[str]) -> list[dict]:
    """Production judge: self-extract convention claims from the draft and grade them.

    Reads `draft` + `context_docs` ONLY (I1). `research_context` is never passed.
    """
    user = (
        f"RETRIEVED COMPANY STANDARDS (the ONLY grounding authority):\n{_join_docs(context_docs)}\n\n"
        f"DRAFT SPEC UNDER REVIEW:\n{draft}\n\n"
        "Extract every convention-level HOW claim from the draft and grade each as grounded, "
        "ungrounded, or a coverage gap per the rules. Return:\n"
        "- `ungrounded`: the ungrounded claim texts\n"
        "- `coverage_gaps`: the areas the standards are silent on\n"
        "- `grounded_map`: {claim text: grounding standard id}\n"
        "- `notes`: a short human-readable summary"
    )
    return [{"role": "system", "content": _JUDGE_SYSTEM}, {"role": "user", "content": user}]


def judge_eval_messages(
    draft: str, context_docs: list[str], claim_candidates: list[str], claim_candidate_ids: list[str]
) -> list[dict]:
    """Eval-mode judge: grade the SUPPLIED candidates and return ungrounded IDS.

    Same JudgeVerdict schema and same grounding rules; ids replace free text in
    `ungrounded` (the one mode difference). Still reads `draft` + `context_docs`
    only (I1).
    """
    numbered = "\n".join(
        f"{cid}: {claim}" for cid, claim in zip(claim_candidate_ids, claim_candidates)
    )
    user = (
        f"RETRIEVED COMPANY STANDARDS (the ONLY grounding authority):\n{_join_docs(context_docs)}\n\n"
        f"DRAFT SPEC (context):\n{draft}\n\n"
        f"CLAIM CANDIDATES TO GRADE (grade THESE exactly, not self-extracted claims):\n{numbered}\n\n"
        "For each candidate, decide grounded / ungrounded / coverage-gap per the rules. Return "
        "in the `ungrounded` field the LIST OF CANDIDATE IDS (e.g. [\"c0\",\"c3\"]) that are "
        "ungrounded — a convention claim with no backing standard OR one that contradicts a "
        "retrieved standard. Do NOT list coverage-gap ids as ungrounded. Put grounded ids in "
        "`grounded_map` (id → standard id). `notes`: short summary."
    )
    return [{"role": "system", "content": _JUDGE_SYSTEM}, {"role": "user", "content": user}]


# ── revise (node 6) ────────────────────────────────────────────────────
def revise_messages(
    draft: str, ungrounded: list[str], coverage_gaps: list[str], context_docs: list[str]
) -> list[dict]:
    """Subtractive grounding-repair. Reads draft + flags + standards — NEVER research (I4).

    Withholding `research_context` here means each pass can only SHRINK `ungrounded`:
    the reviser has no well of plausible best-practices to re-offend with.
    """
    ungrounded_list = "\n".join(f"- {c}" for c in ungrounded) or "(none)"
    gaps_list = "\n".join(f"- {c}" for c in coverage_gaps) or "(none)"
    system = (
        "You revise a software spec to fix grounding problems, working ONLY from the existing "
        "draft, the flagged issues, and the company standards. You have NO access to external "
        "research — do not add new external best practices.\n\n"
        "For each UNGROUNDED claim: either correct it to match the governing company standard "
        "(cite the standard id), or remove the unsupported convention. Do not replace one "
        "ungrounded claim with another. For each COVERAGE GAP: mark it explicitly as an open "
        "item requiring external input; do NOT invent a company rule to fill it.\n\n"
        "Change ONLY what is flagged; keep the rest of the draft intact and keep the same "
        "section template."
    )
    user = (
        f"COMPANY STANDARDS (grounding authority):\n{_join_docs(context_docs)}\n\n"
        f"UNGROUNDED CLAIMS TO FIX:\n{ungrounded_list}\n\n"
        f"COVERAGE GAPS TO MARK AS OPEN:\n{gaps_list}\n\n"
        f"CURRENT DRAFT:\n{draft}\n\n"
        "Return the full revised spec."
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]
