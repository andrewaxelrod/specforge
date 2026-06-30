---
id: ACME-SEC-001
title: Authentication
status: Ratified
owner: Security Engineering
last_reviewed: 2026-04-11
applies_to: All API surfaces
---

# ACME-SEC-001 — Authentication

## Requirements
1. Service-to-service calls MUST use mutual TLS (mTLS).
2. End-user authentication MUST use OAuth 2.0 Bearer tokens. The token MUST be an Acme IdP-issued JWT.
3. Access tokens MUST have a lifetime of **15 minutes**. Refresh tokens MUST NOT exceed 8 hours.
4. JWTs MUST set `iss = https://id.acme.internal` and `aud = acme:svc:<service-name>`. Tokens lacking `exp` MUST be rejected.
5. Static, user-facing API keys are PROHIBITED. Machine keys (batch only) MUST be rotated at least every **90 days**.

Related: ACME-SEC-002 (authorization), ACME-REQ-001.
