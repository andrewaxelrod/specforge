# SpecForge — Feature Text to Hand Off

Run: `python -m specforge.cli --requirement "<feature text>"`

These cover every edge case. The draft is LLM-generated, so wording varies — we check the **judge
behavior**, not exact text.

## Main demo
> **Build a REST API endpoint that lets partners bulk-upload patient lab results via CSV and list them back as HL7 FHIR resources.**

One run hits all three verdict types: grounded (auth, error envelope, request id), ungrounded
contradictions (rate limit ≠ 240, offset pagination, zoneless timestamps), and two coverage gaps the
house standards are silent on — **HIPAA/PHI handling** and **HL7 FHIR / LOINC lab coding**. Both go to
the research channel (Perplexity fills them); neither ever reaches the judge (firewall). The FHIR/LOINC
gap is the clearest "ground vs. research" case: it's a real external standard, not a company rule.

## Edge cases

| Feature text | Tests | Expected |
|---|---|---|
| Add a service-to-service endpoint that returns a single customer record by id. | all-grounded | clean → human; **approve** writes the spec |
| Design a list endpoint with a custom rate limit and `page`/`limit` pagination. | contradiction → ungrounded | flagged (vs 240/min + cursor-only); **reject** writes nothing |
| Build an API to store HIPAA-protected health info (PHI) with audit controls. | coverage gap | standards silent → research channel; research never reaches judge |
| Recommend a catering vendor for the company offsite. | no standard matches | judge **ABSTAINs**, no flood of false flags |
| Design a public API using static API keys, offset pagination, and a 100 req/min limit. | revise loop | re-flags until `MAX_REVISIONS=2`, then human; **edit** to fix |

## Not driven by feature text
- **Fail-loud:** run with an invalid `PERPLEXITY_API_KEY` → run halts, no spec, no fixture.
- **Per-claim recall:** `python -m eval.run_eval` (deterministic, recall ≥ 0.85).
