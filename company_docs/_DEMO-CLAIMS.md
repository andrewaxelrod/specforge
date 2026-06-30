# Demo claims — expected judge verdicts

Drop these convention-level claims into a draft to exercise the judge. Because the
house standards are invented, a correct verdict here can only come from **retrieval**,
not the model's memory — that is the "ground, don't recall" proof.

| Draft claim | Expected verdict | Governing standard |
|---|---|---|
| Errors return `{ error: { code, message, request_id, retryable } }` | **grounded** | ACME-API-004 |
| Service-to-service calls use mTLS | **grounded** | ACME-SEC-001 |
| Each endpoint requires scope `acme.<service>.<resource>.<action>` | **grounded** | ACME-SEC-002 |
| Every request carries `X-Acme-Request-Id` as a UUIDv7 | **grounded** | ACME-REQ-001 |
| Rate limit: **100 requests per minute** | **ungrounded** — no basis, and contradicts the ratified figure | ACME-SEC-004 (240/min) |
| Pagination via `page` and `limit` (offset) | **ungrounded** — contradicts cursor-only rule | ACME-API-003 |
| Timestamps are ISO date strings (no zone) | **ungrounded** — must be RFC 3339 UTC `Z` | ACME-API-002 |
| PII fields may be written to logs for debugging | **ungrounded / violation** | ACME-DAT-001, ACME-OBS-001 |
| The service is HIPAA-compliant for PHI audit controls | **coverage gap** — nothing governs HIPAA specifics → research-channel territory | (none) |

The last row is the one to watch for the *separation* thesis: a real gap the standards
are silent on, which `generate_research_query` should surface and Perplexity should fill —
without that external context ever reaching the judge.
