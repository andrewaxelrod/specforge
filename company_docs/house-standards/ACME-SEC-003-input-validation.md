---
id: ACME-SEC-003
title: Input Validation
status: Ratified
owner: Security Engineering
last_reviewed: 2026-04-11
applies_to: All inbound requests
---

# ACME-SEC-003 — Input Validation

## Requirements
1. All input MUST be validated at the trust boundary against an explicit schema.
2. Requests containing unknown or extra fields MUST be rejected (strict mode). Silently ignoring unexpected fields is PROHIBITED.
3. Maximum request body size is **1 MiB** unless an endpoint explicitly overrides it.
4. Validation failures MUST return `ACME-ERR-VALIDATION` (see ACME-API-004).
5. Queries MUST NOT be constructed by string concatenation; parameterized queries are REQUIRED.

Related: ACME-API-004, ACME-SEC-004.
