---
id: ACME-API-004
title: Error Envelope
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-09
applies_to: All non-2xx responses
---

# ACME-API-004 — Error Envelope

## Requirements
1. Every non-2xx response MUST use this body:
   ```json
   { "error": { "code": "", "message": "", "request_id": "", "retryable": false, "details": [] } }
   ```
2. `code` MUST be drawn from the Acme Error Registry (e.g. `ACME-ERR-VALIDATION`, `ACME-ERR-RATE-LIMIT`, `ACME-ERR-UNAUTHENTICATED`). Free-form codes are PROHIBITED.
3. `message` is human-readable and MUST NOT be parsed by clients for control flow.
4. `request_id` MUST equal the request's `X-Acme-Request-Id` (see ACME-REQ-001).
5. Error bodies MUST NOT contain stack traces, internal hostnames, or SQL.

## HTTP status mapping (subset)
| Condition | Status | code |
|---|---|---|
| Schema/validation failure | 400 | `ACME-ERR-VALIDATION` |
| Missing/invalid token | 401 | `ACME-ERR-UNAUTHENTICATED` |
| Scope denied | 403 | `ACME-ERR-FORBIDDEN` |
| Rate limit exceeded | 429 | `ACME-ERR-RATE-LIMIT` |

Related: ACME-REQ-001, ACME-SEC-004.
