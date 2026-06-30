---
id: ACME-SEC-004
title: Rate Limiting and Quotas
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-12
applies_to: All externally and internally exposed HTTP APIs
---

# ACME-SEC-004 — Rate Limiting and Quotas

**Purpose.** A single source of truth for request limits. Services MUST NOT invent their own numbers.

## Requirements
1. The default limit is **240 requests per minute per API key**.
2. A short burst of up to **480 requests/minute** is tolerated for windows of **10 seconds or less**.
3. Authentication endpoints are limited to **60 requests/minute per user**.
4. Limits are enforced **per API key**, not per source IP.
5. On exceed, the service MUST return `429` with `ACME-ERR-RATE-LIMIT`, a `Retry-After` header (seconds), and `RateLimit-Limit` / `RateLimit-Remaining` / `RateLimit-Reset` headers.
6. Any non-default limit MUST be registered in the Acme Quota Registry and reference a quota tier (`standard`, `partner`, `internal`). Hard-coded ad-hoc limits are PROHIBITED.

Related: ACME-API-004.
