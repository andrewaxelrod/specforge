# SpecForge — Use Case

## The question

> **"Add a list endpoint that returns customers using pagination."**

```bash
python -m specforge.cli --requirement "Add a list endpoint that returns customers using pagination."
```

## What happened (one live run, end to end)

1. **retrieve** pulled the company's own **`ACME-API-003` (Pagination)** standard from the corpus — the grounding authority.
2. **generate_research_query** asked Perplexity only about what the standards *don't* cover (privacy, governance, security for bulk PII listing).
3. **deep_research** (live Perplexity `sonar-deep-research`) returned **~91,000 chars** of external context — used to inform drafting, **never shown to the judge**.
4. **draft** wrote a full spec; the **judge** grounded every pagination rule to `ACME-API-003` and **flagged 13 invented cross-cutting rules** (auth 401/403 codes, audit-log fields, TLS, latency targets, error codes) that no standard backs.
5. **revise** repaired the draft to **zero ungrounded claims** — but the *coverage gaps* (areas the company has no standard for) can't be invented, so the **bounded loop hit `MAX_REVISIONS=2`** and handed the best draft to a human.
6. The human **approved**, and the spec was written to disk.

**The result:** every "how it must behave" rule cites a real standard (`ACME-API-003 §1–§5`); everything ungoverned is explicitly flagged as `[OPEN ITEM]` / an Open Question instead of a hallucinated rule. *Ground, don't recall* — research shaped **what** to build, only the retrieved standard decided **how** it behaves, and the two never crossed (firewall).

📄 **Full trace — the input, every intermediate step, and the output, all in one file:** [`tracibility.md`](tracibility.md)

---

## The exact output

*Verbatim, as written to `outputs/spec.md`:*

# Spec: Customer List Endpoint with Pagination

---

## Problem

There is no API endpoint to retrieve a list of customers. Consuming teams and integrations must either query the database directly or use workarounds, both of which are unsupported, ungoverned, and difficult to maintain. A standard, paginated list endpoint is required so that authorized clients can retrieve customers in a controlled, consistent, and observable way.

---

## Scope

**In scope:**
- A single `GET /v1/customers` endpoint returning a paginated list of customer records
- Cursor-based pagination conforming to **ACME-API-003**
- `page_size` and `page_token` request parameters
- `items[]` and `next_page_token` response fields
- Authentication and authorization gating on the endpoint
- Audit logging of all requests to the endpoint
- Exclusion of soft-deleted customers from default results

**Out of scope:**
- Customer create, update, or delete operations
- Full-text search or complex filter expressions (may be added later per AIP-132 guidance that filtering can be added without breaking changes, but is not required now)
- Sorting controls (deferred; see Open Questions)
- Cross-region or multi-tenant listing
- Total result count in responses (deferred; see Open Questions)
- Field-level role-based filtering beyond a single default response schema (deferred; see Open Questions)
- Export or bulk-download functionality

---

## User Stories

1. **As an internal operations user**, I want to retrieve a paginated list of customers so that I can browse and work with customer records without querying the database directly.

2. **As an API client developer**, I want predictable cursor-based pagination so that I can reliably iterate through all customers page by page without missing or duplicating records due to concurrent writes.

3. **As a platform engineer**, I want all list requests to be audit-logged so that we have an observable record of who accessed customer data and how much was retrieved.

4. **As a security engineer**, I want page tokens to be opaque, short-lived, and free of PII so that tokens cannot be decoded by clients or used to infer internal data structures.

5. **As a product manager**, I want soft-deleted customers excluded from default results so that consumers see only active customers unless they explicitly request otherwise.

---

## Functional Requirements

### Pagination (ACME-API-003)

1. The endpoint **MUST** use cursor-based pagination. Offset-based pagination (`page` + `limit` or numeric offsets) is **PROHIBITED** (ACME-API-003 §1).
2. The request **MAY** include a `page_size` parameter (integer). Default is **50**; maximum is **200**. Values exceeding 200 **MUST** be silently coerced to 200. A value of `0` **MUST** be treated as the default (50). A negative value **MUST** return an error (ACME-API-003 §2). *(The specific HTTP status code and error body shape for a negative `page_size` are an open item — see Open Questions, Error Handling.)*
3. The request **MAY** include a `page_token` parameter (opaque `base64url` string). Omitting it begins iteration from the first page (ACME-API-003 §2).
4. The response **MUST** include `items[]` (array of customer objects) and `next_page_token` (string) (ACME-API-003 §3).
5. When the final page is reached, `next_page_token` **MUST** be an empty string `""` (ACME-API-003 §3).
6. `page_token` **MUST** be opaque to clients and **MUST NOT** encode PII or expose internal cursor offsets in any recoverable form (ACME-API-003 §4).
7. Page tokens **MUST** expire no later than **1 hour** after issuance (ACME-API-003 §5). The response contract for an expired or structurally invalid token is an open item — see Open Questions, Error Handling.
8. The endpoint **MAY** return fewer results than `page_size`, including zero results on a non-final page, without this indicating end-of-collection. End-of-collection is signalled **only** by an empty `next_page_token`.

### Customer Records

9. The response **MUST** exclude soft-deleted customers by default.
10. The response **MUST** return only active customers unless a future `show_deleted` parameter is introduced (deferred; see Open Questions).
11. Each item in `items[]` **MUST** include at minimum: `id`, `created_at`, `updated_at`. Additional fields are subject to the agreed response schema (see Data Model).

### Authentication and Authorization

12. **[OPEN ITEM — requires external input]** Authentication requirements and the response contract for unauthenticated requests (e.g., HTTP 401) are not governed by any retrieved company standard. The requirement that the endpoint must require authentication and the specific status code for unauthenticated requests must be confirmed against the applicable company authentication standard before this spec is finalised.
13. **[OPEN ITEM — requires external input]** Authorization requirements, the permission model, and the response contract for callers lacking required permissions (e.g., HTTP 403) are not governed by any retrieved company standard. These must be confirmed against the applicable company authorization standard before this spec is finalised.

### Audit Logging

14. **[OPEN ITEM — requires external input]** Whether every request must produce an audit log entry, which fields that entry must contain, and what data-classification or PII-redaction rules apply to log content are not governed by any retrieved company standard. These requirements must be confirmed against the applicable company audit-logging and data-classification standards before this spec is finalised.

### Error Handling

15. **[OPEN ITEM — requires external input]** The HTTP status code, error code name, and error response body shape for an expired or structurally invalid `page_token` are not governed by any retrieved company standard. ACME-API-003 §5 establishes the 1-hour expiry requirement but does not specify the response contract. These must be confirmed against the applicable company error-handling standard.
16. **[OPEN ITEM — requires external input]** The HTTP status code, error code name, and error response body shape for a negative `page_size` are not governed by any retrieved company standard. ACME-API-003 is silent on this; the error response contract must be confirmed against the applicable company error-handling standard.
17. **[OPEN ITEM — requires external input]** The response contract for server errors (status code, message policy, detail-surfacing rules) and the error response body schema are not governed by any retrieved company standard. These must be confirmed against the applicable company error-handling standard.

---

## Non-Functional Requirements

1. **Latency:** p99 response time for a single page request (default page size) **SHOULD** be under 500 ms under normal load. *(Target; threshold to be confirmed — see Open Questions.)*
2. **Throughput:** The endpoint **MUST** be capable of handling concurrent requests from multiple authorized clients without data corruption or cursor collision.
3. **Token opacity:** Page tokens **MUST** be opaque to clients and **MUST NOT** encode PII or internal offsets in any client-recoverable form (ACME-API-003 §4). The specific cryptographic mechanism (e.g., encryption scheme, signing library) required to achieve this is an open item — see Open Questions.
4. **Consistency:** Pagination **SHOULD** provide stable results within a single iteration session; records inserted or deleted mid-iteration **MAY** appear or be absent, but the cursor **MUST NOT** cause the server to crash or return an error solely due to concurrent data changes.
5. **Availability:** The endpoint **SHOULD** meet the service's existing SLA. *(Specific target to be confirmed — see Open Questions.)*
6. **Observability:** **[OPEN ITEM — requires external input]** Whether request count, error rate, and latency metrics must be emitted, and in what form, is not governed by any retrieved company standard. Observability requirements must be confirmed against the applicable company observability standard.
7. **Transport security:** **[OPEN ITEM — requires external input]** Whether all traffic must be served over TLS is not governed by any retrieved company standard. Transport security requirements must be confirmed against the applicable company security standard.

---

## API Sketch

### Request

```
GET /v1/customers
```

**Query Parameters**

| Parameter    | Type    | Required | Default | Constraints                              |
|--------------|---------|----------|---------|------------------------------------------|
| `page_size`  | integer | No       | 50      | 1–200; 0 treated as default; negative → error (contract TBD) |
| `page_token` | string  | No       | —       | Opaque `base64url`; expires ≤ 1 hour after issuance (ACME-API-003) |

**Headers**

| Header          | Required | Notes                          |
|-----------------|----------|--------------------------------|
| `Authorization` | Yes      | Bearer token or equivalent *(authentication contract is an open item — see Open Questions)* |

**Example Request — First Page**
```
GET /v1/customers?page_size=25
Authorization: Bearer <token>
```

**Example Request — Subsequent Page**
```
GET /v1/customers?page_size=25&page_token=eyJjdXJzb3IiOiJ4eXoifQ
Authorization: Bearer <token>
```

---

### Response

**HTTP 200 OK**

```json
{
  "items": [
    {
      "id": "cus_01HZ9K2ABCDEF",
      "email": "alice@example.com",
      "name": "Alice Example",
      "status": "active",
      "created_at": "2024-03-15T10:22:00Z",
      "updated_at": "2025-01-10T08:00:00Z"
    }
  ],
  "next_page_token": "eyJjdXJzb3IiOiJ5eXoifQ"
}
```

When the final page is reached:
```json
{
  "items": [ ... ],
  "next_page_token": ""
}
```

**Error Responses**

> **Note:** HTTP status codes, error code names, and the error response body schema in the table below are provisional. The applicable company error-handling standard has not been retrieved; all error-response contracts are open items (see Open Questions). The table is retained to document intent, not to specify a ratified contract.

| HTTP Status | Error Code            | Condition                                      |
|-------------|-----------------------|------------------------------------------------|
| TBD         | TBD                   | Token expired or structurally invalid          |
| TBD         | TBD                   | `page_size` is negative                        |
| TBD         | TBD                   | Missing or invalid authentication credential   |
| TBD         | TBD                   | Caller lacks required authorization            |
| TBD         | TBD                   | Unexpected server error                        |

**Error Response Body**

> **[OPEN ITEM — requires external input]** The error response body schema (e.g., field names, nesting structure, code naming conventions) is not governed by any retrieved company standard and must be confirmed against the applicable company error-handling standard.

---

## Data Model

### Customer (response item)

| Field        | Type     | Nullable | Notes                                                    |
|--------------|----------|----------|----------------------------------------------------------|
| `id`         | string   | No       | Stable opaque customer identifier                        |
| `email`      | string   | No       | Primary email address                                    |
| `name`       | string   | No       | Display name                                             |
| `status`     | string   | No       | Enum: `active`. (Soft-deleted customers excluded by default; see Open Questions for `deleted` exposure.) |
| `created_at` | datetime | No       | ISO 8601 / RFC 3339, UTC                                 |
| `updated_at` | datetime | No       | ISO 8601 / RFC 3339, UTC                                 |

> **Note:** The response schema above is a minimal baseline. Field-level role-based filtering (e.g., suppressing `email` for certain caller roles) is identified as a privacy-relevant concern but is **not** specified here as a ratified company rule. It is raised as an Open Question.

### Page Token (internal, never exposed in decoded form)

The token encodes enough server-side state to resume iteration (e.g., a reference to the last-seen cursor position). It **MUST NOT** contain PII or raw database offsets in any client-recoverable form (ACME-API-003 §4). The token **MUST** carry or reference its expiry time so the server can reject expired tokens (ACME-API-003 §5). The specific cryptographic mechanism used to achieve opacity is an open item — see Open Questions.

### Audit Log Entry (internal)

> **[OPEN ITEM — requires external input]** The required fields, content, and data-classification rules for audit log entries are not governed by any retrieved company standard. The schema below is illustrative only and must be confirmed against the applicable company audit-logging and data-classification standards before implementation.

| Field              | Type     | Notes                                      |
|--------------------|----------|--------------------------------------------|
| `timestamp`        | datetime | UTC                                        |
| `caller_identity`  | string   | Authenticated principal identifier         |
| `page_size`        | integer  | Value used for the request                 |
| `page_token_used`  | boolean  | Whether a continuation token was supplied  |
| `records_returned` | integer  | Count of items in the response             |
| `request_id`       | string   | Correlation ID for tracing *(correlation ID conventions are an open item — see Open Questions)* |

---

## Edge Cases

1. **Expired page token:** Client presents a token older than 1 hour. Server **MUST** reject the token (ACME-API-003 §5). The specific error response contract is an open item — see Open Questions, Error Handling. Client must restart iteration from the first page.

2. **Tampered or malformed page token:** Token fails server-side verification. Server **MUST** reject the token. The specific error response contract is an open item — see Open Questions, Error Handling.

3. **`page_size` of 0:** Treated as default (50). No error returned.

4. **`page_size` exceeding 200:** Silently coerced to 200. No error returned (ACME-API-003 §2).

5. **Negative `page_size`:** Returns an error. The specific error response contract is an open item — see Open Questions, Error Handling.

6. **Customer deleted mid-iteration:** A record deleted between two page requests may be absent from results. This is expected behavior for cursor-based pagination and **MUST NOT** cause an error.

7. **Customer inserted mid-iteration:** A newly created customer may or may not appear in an in-progress iteration, depending on cursor position. This is acceptable; the endpoint makes no guarantee of capturing records created after iteration begins.

8. **Empty customer table:** The response **MUST** be `200 OK` with `items: []` and `next_page_token: ""`.

9. **Cursor record deleted:** If the internal record used as the cursor anchor has been hard-deleted, the server **MUST** handle this gracefully (e.g., advance to the next valid position) and **MUST NOT** return a 5xx error.

10. **All remaining customers are soft-deleted:** The server **MAY** return one or more pages with `items: []` before reaching `next_page_token: ""`. Clients **MUST** tolerate empty `items[]` on non-final pages.

11. **Concurrent high-volume iteration by multiple clients:** Each client's cursor is independent. No cross-client state is shared. Rate-limiting behavior (if applied) is a deployment concern and is noted in Open Questions.

---

## Acceptance Criteria

1. `GET /v1/customers` with no parameters returns HTTP 200 with an `items` array of at most 50 customer objects and a `next_page_token` string field. *(ACME-API-003 §2, §3)*

2. Supplying `page_size=10` returns at most 10 items per page. *(ACME-API-003 §2)*

3. Supplying `page_size=500` returns at most 200 items and does not return an error. *(ACME-API-003 §2)*

4. Supplying `page_size=-1` returns an error response. *(ACME-API-003 §2; specific status code and error body are an open item — see Open Questions, Error Handling.)*

5. Iterating through all pages using successive `next_page_token` values yields every active customer exactly once, with no duplicates and no omissions of records that existed before iteration began.

6. The final page of results has `next_page_token` equal to `""` (empty string). *(ACME-API-003 §3)*

7. A `page_token` presented more than 1 hour after issuance is rejected. *(ACME-API-003 §5; specific status code and error body are an open item — see Open Questions, Error Handling.)*

8. A structurally invalid or tampered `page_token` is rejected. *(ACME-API-003 §4; specific status code and error body are an open item — see Open Questions, Error Handling.)*

9. An unauthenticated request is rejected. *(Specific status code is an open item — see Open Questions.)*

10. A request from an authenticated caller without the required permission is rejected. *(Specific status code is an open item — see Open Questions.)*

11. Soft-deleted customers do not appear in any page of results under default parameters.

12. An empty customer table returns HTTP 200 with `items: []` and `next_page_token: ""`.

13. Every request produces an audit log entry. *(Required fields and content are an open item — see Open Questions.)*

14. The decoded content of a `next_page_token` is not interpretable by a client (i.e., it is not plain JSON, a plain offset, or a plain record ID). *(ACME-API-003 §4)*

15. Observability instrumentation is in place. *(Specific metrics and emission requirements are an open item — see Open Questions.)*

---

## Open Questions

| # | Question | Owner | Impact |
|---|----------|-------|--------|
| 1 | **Rate limiting and quotas:** Should per-client rate limits or total-records-per-session quotas be enforced on this endpoint to mitigate scraping risk? No company standard currently governs this. | Platform Engineering / Security | Security, NFR |
| 2 | **Field-level role-based filtering:** Is there a company standard governing field-level access control on list responses, or should a per-role response schema be defined for this endpoint? | Platform Engineering / Privacy | Data Model, Auth |
| 3 | **`show_deleted` parameter:** Should a `show_deleted=true` query parameter be supported to expose soft-deleted customers to privileged callers (e.g., compliance tooling)? If so, what authorization scope gates it? | Product / Legal | Functional Requirements |
| 4 | **Sorting:** Should the endpoint support an `order_by` parameter? The default sort order (e.g., by `created_at` ascending, or by internal ID) must be defined and documented now to avoid implicit breaking changes later. | Product / Platform Engineering | API contract |
| 5 | **Total result count:** Should a `total_size` field be optionally returned (e.g., via a `Prefer: return=total-count` header)? No company standard currently addresses this. | Product / Platform Engineering | NFR, API contract |
| 6 | **Latency and availability SLA targets:** What are the agreed p99 latency and availability targets for this endpoint? The 500 ms p99 figure in the NFRs is a placeholder pending confirmation from Platform Engineering. | Platform Engineering | NFR |
| 7 | **Filtering on customer attributes:** Should the endpoint support a `filter` query parameter (e.g., by `status`, `created_at` range)? This is deferred but should be decided before the endpoint is adopted broadly. | Product / Security | Functional Requirements |
| 8 | **Page token construction mechanism:** The specific cryptographic mechanism for token opacity (e.g., AES-GCM encryption, HMAC-signed payload) is not specified here, and no retrieved company standard mandates a particular approach. ACME-API-003 §4 requires opacity but not the crypto mechanism. Which approved library or service must be used? Is there a company standard for token signing/encryption that applies? | Platform Engineering / Security | NFR, Security |
| 9 | **Consent and suppression-state filtering:** Is this endpoint intended for any use case where suppression state must be enforced at the API layer, or is that the responsibility of consuming clients? No company standard currently governs this. | Legal / Privacy | Functional Requirements |
| 10 | **Response schema versioning:** As additional fields are added to the customer object over time, how will backwards compatibility be managed? Is there an existing company standard for response schema evolution that applies here? | Platform Engineering | API contract |
| 11 | **Authentication requirements and unauthenticated-response contract:** No retrieved company standard governs authentication requirements or the HTTP status code for unauthenticated requests. The applicable company authentication standard must be identified and applied before this spec is finalised. | Platform Engineering / Security | Functional Requirements, API contract |
| 12 | **Authorization / permission model and permission-denied contract:** No retrieved company standard governs the authorization model or the HTTP status code for permission-denied responses. The applicable company authorization standard must be identified and applied before this spec is finalised. | Platform Engineering / Security | Functional Requirements, API contract |
| 13 | **Audit logging — required fields, content, and PII-redaction rules:** No retrieved company standard governs audit logging content or requirements, including which fields must be captured and what customer data (if any) may appear in log entries. The applicable company audit-logging and data-classification standards must be identified and applied before this spec is finalised. | Platform Engineering / Privacy / Legal | Functional Requirements, Data Model |
| 14 | **Transport security (TLS) requirements:** No retrieved company standard governs transport security requirements. The applicable company security standard must be identified and applied before this spec is finalised. | Platform Engineering / Security | NFR |
| 15 | **Observability / metrics emission requirements:** No retrieved company standard governs which metrics must be emitted or in what form. The applicable company observability standard must be identified and applied before this spec is finalised. | Platform Engineering | NFR |
| 16 | **Error-response body schema, error-code naming conventions, and HTTP status mapping:** No retrieved company standard defines the error response body schema, error code names (e.g., `INVALID_PAGE_TOKEN`, `INVALID_ARGUMENT`, `INTERNAL`), or the mapping of error conditions to HTTP status codes. The applicable company error-handling standard must be identified and applied before this spec is finalised. This affects Functional Requirements §§15–17, the API Sketch error table, and Acceptance Criteria §§4, 7, 8, 9, 10. | Platform Engineering | API contract, Functional Requirements |
| 17 | **Request identification / correlation ID conventions:** No retrieved company standard governs whether a `request_id` correlation ID must be present, how it is generated, or how it is surfaced (e.g., in headers or log entries). The applicable company standard must be identified and applied before this spec is finalised. | Platform Engineering | NFR, Data Model |