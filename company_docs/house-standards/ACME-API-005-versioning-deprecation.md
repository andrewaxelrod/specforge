---
id: ACME-API-005
title: Versioning and Deprecation
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-09
applies_to: All HTTP APIs
---

# ACME-API-005 — Versioning and Deprecation

## Requirements
1. Breaking changes MUST be released under a new URI major version (`/v{n+1}`).
2. Within a major version, only backward-compatible (additive) changes are permitted. Removing or renaming a field is a breaking change.
3. A deprecated version MUST remain available for at least **180 days** after deprecation is announced.
4. Deprecated endpoints MUST return the `Deprecation` header and a `Sunset` header (RFC 8594) with the removal date.
5. Every version change MUST be recorded in the service changelog. Silent behavior changes are PROHIBITED.

Related: ACME-API-001.
