---
id: ACME-SEC-002
title: Authorization
status: Ratified
owner: Security Engineering
last_reviewed: 2026-04-11
applies_to: All endpoints
---

# ACME-SEC-002 — Authorization

## Requirements
1. Access MUST be deny-by-default.
2. Permissions MUST be expressed as scopes named `acme.<service>.<resource>.<action>` (e.g. `acme.ats.candidate.read`).
3. Every endpoint MUST declare its required scope in its OpenAPI spec.
4. Object-level authorization checks (does this subject own/may access this specific resource) are REQUIRED on every resource access. Endpoint-level scope alone is INSUFFICIENT.
5. Privilege-escalation paths MUST emit an audit event (see ACME-OBS-001).

Related: ACME-SEC-001, ACME-OBS-001.
