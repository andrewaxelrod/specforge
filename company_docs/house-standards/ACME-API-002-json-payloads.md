---
id: ACME-API-002
title: JSON Payload Conventions
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-09
applies_to: All JSON request/response bodies
---

# ACME-API-002 — JSON Payload Conventions

## Requirements
1. JSON field names MUST be `snake_case`.
2. Timestamps MUST be RFC 3339, in UTC, with a `Z` suffix (e.g. `2026-04-09T14:03:00Z`). Local offsets are PROHIBITED.
3. Monetary values MUST be represented as `{ "amount_minor": <integer>, "currency": "<ISO-4217>" }`. Floating-point money is PROHIBITED.
4. Enumerated values MUST be `SCREAMING_SNAKE_CASE` strings, never integers.
5. An absent field and a `null` field have distinct meaning; each field's null-semantics MUST be documented.
6. Durations MUST use ISO 8601 (`PT15M`).

Related: ACME-API-004 (errors), ACME-DAT-001 (PII fields).
