---
id: ACME-DAT-001
title: Data Classification and PII Handling
status: Ratified
owner: Security Engineering
last_reviewed: 2026-04-11
applies_to: All persisted and transmitted data
---

# ACME-DAT-001 — Data Classification and PII Handling

## Requirements
1. Every field MUST carry one of four classifications: `PUBLIC`, `INTERNAL`, `CONFIDENTIAL`, `RESTRICTED`.
2. Any field tagged `pii:true` is `CONFIDENTIAL` at minimum.
3. PII MUST be encrypted at rest using envelope encryption (a per-tenant data key wrapped by KMS).
4. PII MUST NOT appear in URLs, log lines, or pagination tokens.
5. Right-to-erasure requests MUST be honored within **30 days**.
6. Read access to `RESTRICTED` data MUST emit an audit event (see ACME-OBS-001).

Related: ACME-API-003, ACME-OBS-001.
