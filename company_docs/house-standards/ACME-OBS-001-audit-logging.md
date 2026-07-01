---
id: ACME-OBS-001
title: Audit Logging
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-12
applies_to: All state-changing operations
---

# ACME-OBS-001 — Audit Logging

## Requirements
1. Every state-changing request MUST emit exactly one audit event containing: `actor` (subject), `action`, `resource`, `request_id`, `occurred_at` (RFC 3339, UTC), `source_ip`, and `outcome`.
2. The audit log MUST be append-only and immutable.
3. Audit events MUST be retained for **400 days**.
4. Audit events MUST NOT contain PII payloads, secrets, or full request bodies.
5. The audit event MUST be persisted before the response is returned to the client.

Related: ACME-REQ-001, ACME-DAT-001, ACME-SEC-002.
