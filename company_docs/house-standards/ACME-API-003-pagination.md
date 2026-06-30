---
id: ACME-API-003
title: Pagination
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-09
applies_to: All list endpoints
---

# ACME-API-003 — Pagination

## Requirements
1. List endpoints MUST use cursor-based pagination. Offset/`page`+`limit` pagination is PROHIBITED.
2. Requests MAY include `page_size` (default **50**, maximum **200**) and `page_token` (opaque, `base64url`).
3. Responses MUST return `items[]` and `next_page_token`. `next_page_token` MUST be an empty string when the final page is reached.
4. `page_token` MUST be opaque to clients and MUST NOT encode PII or internal offsets.
5. Page tokens MUST expire no later than 1 hour after issuance.

Related: ACME-DAT-001 (no PII in tokens).
