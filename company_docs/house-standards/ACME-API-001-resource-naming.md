---
id: ACME-API-001
title: Resource Naming and URL Structure
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-09
applies_to: All HTTP APIs (internal and external)
---

# ACME-API-001 — Resource Naming and URL Structure

**Purpose.** One predictable URL shape across every Acme service.

## Requirements
1. Resource paths MUST be lowercase `kebab-case`. Underscores in paths are PROHIBITED.
2. Collections MUST be named with plural nouns (`/candidate-pipelines`, not `/candidatePipeline`).
3. Paths MUST NOT contain verbs. Actions are modeled as sub-resources or as a POST to the collection; RPC-style verbs (`/getUser`) are PROHIBITED.
4. Resource identifiers MUST be opaque `ULID` strings. Sequential integer IDs MUST NOT be exposed in URLs.
5. APIs MUST use URI major versioning: `/v{n}/...`. Minor/patch versions MUST NOT appear in the path.
6. Path nesting MUST NOT exceed depth 3.

## Example
`GET /v2/candidate-pipelines/{pipeline_id}/stages`

Related: ACME-API-005 (versioning), ACME-API-002 (payloads).
