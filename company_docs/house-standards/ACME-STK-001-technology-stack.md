---
id: ACME-STK-001
title: Approved Technology Stack
status: Ratified
owner: Platform Engineering
last_reviewed: 2026-06-30
applies_to: All new backend services and APIs
---

# ACME-STK-001 — Approved Technology Stack

**Purpose.** A single source of truth for the language, framework, and core dependencies of new
services. Teams MUST NOT introduce off-list technology without a registered exception.

## Requirements
1. Backend services MUST be written in **Python 3.12** (or a later 3.x). New services in other
   languages (Node.js, Go, Java) are PROHIBITED without an approved exception.
2. HTTP APIs MUST use **FastAPI** with **Pydantic v2** models. Flask and Django REST Framework are
   legacy and PROHIBITED for new services.
3. Services MUST run on **ASGI** via **Uvicorn** (fronted by Gunicorn in production). Synchronous
   WSGI servers are PROHIBITED for new services.
4. Relational data MUST use **PostgreSQL 16**, accessed through **SQLAlchemy 2.x** with **Alembic**
   migrations. Raw, string-interpolated SQL is PROHIBITED (see ACME-SEC-003).
5. Outbound HTTP MUST use **httpx**. Caching MUST use **Redis**; async messaging MUST use
   **Apache Kafka**.
6. Dependencies MUST be managed with **uv** and declared in `pyproject.toml` with pinned versions.
   Services MUST be packaged as **OCI containers** (Docker) and deployed to **Kubernetes**.
7. Tests MUST use **pytest**.

Related: ACME-SEC-001 (auth), ACME-SEC-003 (input validation), ACME-API-002 (payloads).
