---
id: ACME-REQ-001
title: Request Identification and Tracing
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-04-12
applies_to: All inbound requests
---

# ACME-REQ-001 — Request Identification and Tracing

## Requirements
1. Every inbound request MUST carry an `X-Acme-Request-Id` header whose value is a **UUIDv7**.
2. If the header is absent, the API gateway MUST generate one before the request reaches the service.
3. Services MUST propagate the W3C `traceparent` header to all downstream calls.
4. The `request_id` MUST be echoed in every response and in the error envelope (see ACME-API-004).
5. Every log line MUST include the `request_id`; it is the correlation key across services.

Related: ACME-API-004, ACME-OBS-001.
