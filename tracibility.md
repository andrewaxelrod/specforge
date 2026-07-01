# SpecForge — Full Run Trace (self-contained)

> One complete **live** run, end to end: the input, every intermediate artifact each node produced (full, untruncated), and the final delivered spec. Reconstructed from the LangSmith trace — nothing summarized, nothing stubbed.

- **run_id / trace_id:** `618de6dd-9822-4c65-8ba4-9236db8ed08c`  ·  project `specforge-dev`
- **Trace URL:** https://smith.langchain.com/o/b8978f1d-deae-5b81-9918-7a7670e77e39/projects/p/3d3fc9a8-30c6-49f6-8d7e-8f320c2b597d/r/618de6dd-9822-4c65-8ba4-9236db8ed08c?poll=true
- **Started → finished (UTC):** 2026-07-01T15:17:24.730447+00:00 → 2026-07-01T15:29:23.199402+00:00  ·  **wall-clock:** 718.468955s
- **Config:** retrieve = Voyage `voyage-3.5` + FAISS (threshold 0.4); `generate_research_query`/`judge` = `claude-opus-4-8`; `deep_research` = Perplexity `sonar-deep-research` (effort `high`); `draft`/`revise` = `claude-sonnet-4-6`; judge structured output via `function_calling`

**Execution order** (the graph's real path, one line per node span):

```
  +    0.0s  retrieve                 (0.9s)
  +    0.9s  generate_research_query  (8.9s)
  +    9.9s  deep_research            (363.9s)
  +  373.8s  draft                    (89.4s)
  +  463.2s  judge                    (27.6s)
  +  490.8s  route_after_judge        (0.0s)
  +  490.8s  revise                   (96.8s)
  +  587.7s  judge                    (15.8s)
  +  603.5s  route_after_judge        (0.0s)
  +  603.5s  revise                   (96.0s)
  +  699.5s  judge                    (19.0s)
  +  718.5s  route_after_judge        (0.0s)
  +  718.5s  human_approval           (0.0s)
  +  718.5s  human_approval           (0.0s)
  +  718.5s  route_after_approval     (0.0s)
  +  718.5s  finalize                 (0.0s)
```

---

## INPUT — the one-line requirement

~~~
Add a list endpoint that returns customers using pagination.
~~~

---

## ① `retrieve` — company standards (the grounding authority)

- signal: **standards_matched**  ·  best_score: **0.49209052324295044**  ·  matched: True
- retrieved **5 standards** — the ONLY context the judge is allowed to grade against:

**Standard 1**
~~~
[ACME-API-003] Pagination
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
~~~

**Standard 2**
~~~
[zalando-pagination]
[[pagination]]
= REST Design - Pagination


[#159]
== {MUST} support pagination

Access to lists of data items must support pagination to protect the service
against overload as well as to support client side iteration and batch
processing experience. This holds true for all lists that are (potentially)
larger than just a few hundred entries.

There are two well known page iteration techniques:

* **Offset-based pagination**: numeric offset identifies the first page-entry
* **Cursor-based pagination** — aka key-based pagination: a unique key
  identifies the first page-entry (see also
  https://dev.twitter.com/overview/api/cursoring[Twitter API] or
  https://developers.facebook.com/docs/graph-api/results[Facebook API])

:smashing-pagination: https://www.smashingmagazine.com/2016/03/pagination-infinite-scrolling-load-more-buttons/

The technical conception of pagination should also consider user experience
(see {smashing-pagination}[Pagination Usability Findings In eCommerce]), for
instance, jumping to a specific page is far less used than navigation via
{next}/{prev} page links (see <<161>>). This favors an API design using
cursor-based instead of offset-based pagination -- see <<160>>.

**Note:** To provide a consistent look and feel of pagination patterns,
you must stick to the common query parameter names defined in <<137>>.



[#160]
== {SHOULD} prefer cursor-based pagination, avoid offset-based pagination

Cursor-based pagination is usually better and more efficient when compared to
offset-based pagination. Especially when it comes to high-data volumes and/or
storage in NoSQL databases.

Before choosing cursor-based pagination, consider the following trade-offs:

* Usability/framework support:
  ** Offset-based pagination is more widely known than cursor-based pagination,
    so it has more framework support and is easier to use for API clients.
* Use case - jump to a certain page:
  ** If jumping to a particular page in a range (e.g., 51 of 100) is really a
   required use case, cursor-based navigation may not be feasible.
* Data changes may lead to anomalies in result pages:
  ** Offset-based pagination may create duplicates or lead to missing entries
     if rows are inserted or deleted between two subsequent paging requests.
  ** If implemented incorrectly, cursor-based pagination may fail when the
     cursor entry has been deleted before fetching the pages.
* Performance considerations - efficient server-side processing using
  offset-based pagination is hardly feasible for:
  ** Very big data sets, especially if they cannot reside in the main memory of
     the database.
  ** Sharded or NoSQL databases.

The {cursor} used for pagination is an opaque pointer to a page, that must
never be *inspected* or *constructed* by clients. It usually encodes (encrypts)
the page position, i.e. the unique identifier of the first or last page
element, the pagination direction, and the applied query filters (or a hash
over these) to safely recreate the collection (see also best practice
<<cursor-based-pagination>> below).


[#248]
== {SHOULD} use pagination response page object

[[pagination-fields]]
For iterating over collections (result sets) we propose to either use cursors
(see <<160>>) or simple hypertext control links (see <<161>>). To implement
these in a consistent way, we have defined a response page object pattern with
the following field semantics:

* [[self]]{self}: the link or cursor pointing to the same page.
* [[first]]{first}: the link or cursor pointing to the first page.
* [[prev]]{prev}: the link or cursor pointing to the previous page. 
It is not provided, if it is the first page. 
* [[next]]{next}: the link or cursor pointing to the next page.
It is not provided, if it is the last page. 
* [[last]]{last}: the link or cursor pointing to the last page.

Pagination responses should contain the following additional array field to
transport the page content:

* [[items]]{items}: array of resources, holding all the items of the current
  page ({items} may be replaced by a resource name).

For responses to {GET-with-body} operations, the applied query filters **should** be
(and for normal {GET} may be) returned using the following field:

* [[query]]{query}: object containing the query filters applied in the search
  request to filter the collection resource. This can be directly used as the
  request body when following the pagination links.

In conclusion, the standard response page using plain <<160, cursors>> or <<161,
pagination links>> may be defined as follows:

[source,yaml]
----
ResponsePage:
  type: object
  required:
    - items
  properties:
    self:
      description: Pagination link|cursor pointing to the current page.
      type: string
      format: uri|cursor
    first:
      description: Pagination link|cursor pointing to the first page.
      type: string
      format: uri|cursor
    prev:
      description: Pagination link|cursor pointing to the previous page.
      type: string
      format: uri|cursor
    next:
      description: Pagination link|cursor pointing to the next page.
      type: string
      format: uri|cursor
    last:
      description: Pagination link|cursor pointing to the last page.
      type: string
      format: uri|cursor

    query:
      description: >
        Object containing the query filters applied to the collection resource.
        This can be directly used as a request body (together with the cursors/links)
        when requesting other pages.
      type: object
      properties: ...

    items:
      description: Array of collection items.
      type: array
      required: false
      items:
        type: ...
----

*Note:* While you may support plain cursors for {next}, {prev}, {first}, {last}, and
{self}, it is best practice to replace these with pagination links -- see
<<161>>.


[#161]
== {SHOULD} use pagination links

To simplify client design, APIs should support <<165, simplified hypertext
controls>> as standard pagination links where applicable:

[source,json]
----
{
  "self": "https://my-service.zalandoapis.com/resources?cursor=<self-position>",
  "first": "https://my-service.zalandoapis.com/resources?cursor=<first-position>",
  "prev": "https://my-service.zalandoapis.com/resources?cursor=<previous-position>",
  "next": "https://my-service.zalandoapis.com/resources?cursor=<next-position>",
  "last": "https://my-service.zalandoapis.com/resources?cursor=<last-position>",
  "query": {
    "query-param-<1>": ...,
    "query-param-<n>": ...
  },
  "items": [...]
}
----

For {GET-with-body} operations, the `query` object can to be used as a request
body with either of these links. (It should be equivalent to just resend
the original body.)

See also <<248>> for details on the pagination fields and page result object.

See also <<217>> for what kind of URLs to use (absolute ones, with the same base
URL as the original request).

[#254]
== {SHOULD} avoid a total result count

In pagination responses you should generally avoid providing a _total result
count_, since calculating it is a costly operation that is usually not required
by clients. Counting the total number of results for complex queries usually
requires a full scan of all involved indexes, as it is difficult to calculate
and cache it in advance. While this is only an implementation detail, it is
important to consider that providing these total counts over the life-span
of a service might become expensive as the data set grows over time.

As clients may integrate against these counts over time alongside data
set growth, removing them will be more difficult than not providing them
in the first place.

If your consumer really requires a total result count in the response, you may
support this requirement via the {Prefer} header adding the directive
`return=total-count` (see also <<181>>).
~~~

**Standard 3**
~~~
[158] Pagination
---
id: 158
state: approved
created: 2019-02-18
placement:
  category: design-patterns
  order: 60
---

# Pagination

APIs often need to provide collections of data, most commonly in the [List][]
standard method. However, collections can often be arbitrarily sized, and also
often grow over time, increasing lookup time as well as the size of the
responses being sent over the wire. Therefore, it is important that collections
be paginated.

## Guidance

RPCs returning collections of data **must** provide pagination _at the outset_,
as it is a [backwards-incompatible change](#backwards-compatibility) to add
pagination to an existing method.

```proto
// The request structure for listing books.
message ListBooksRequest {
  // The parent, which owns this collection of books.
  // Format: publishers/{publisher}
  string parent = 1 [
    (google.api.field_behavior) = REQUIRED,
    (google.api.resource_reference) = {
      child_type: "library.googleapis.com/Book"
    }];

  // The maximum number of books to return. The service may return fewer than
  // this value.
  // If unspecified, at most 50 books will be returned.
  // The maximum value is 1000; values above 1000 will be coerced to 1000.
  int32 page_size = 2;

  // A page token, received from a previous `ListBooks` call.
  // Provide this to retrieve the subsequent page.
  //
  // When paginating, all other parameters provided to `ListBooks` must match
  // the call that provided the page token.
  string page_token = 3;
}

// The response structure from listing books.
message ListBooksResponse {
  // The books from the specified publisher.
  repeated Book books = 1;

  // A token that can be sent as `page_token` to retrieve the next page.
  // If this field is omitted, there are no subsequent pages.
  string next_page_token = 2;
}
```

- Request messages for collections **should** define an `int32 page_size`
  field, allowing users to specify the maximum number of results to return.
  - The `page_size` field **must not** be required.
  - If the user does not specify `page_size` (or specifies `0`), the API
    chooses an appropriate default, which the API **should** document. The API
    **must not** return an error.
  - If the user specifies `page_size` greater than the maximum permitted by the
    API, the API **should** coerce down to the maximum permitted page size.
  - If the user specifies a negative value for `page_size`, the API **must**
    send an `INVALID_ARGUMENT` error.
  - The API **may** return fewer results than the number requested (including
    zero results), even if not at the end of the collection.
- Request messages for collections **should** define a `string page_token`
  field, allowing users to advance to the next page in the collection.
  - The `page_token` field **must not** be required.
  - If the user changes the `page_size` in a request for subsequent pages, the
    service **must** honor the new page size.
  - The user is expected to keep all other arguments to the RPC the same; if
    any arguments are different, the API **should** send an `INVALID_ARGUMENT`
    error.
- The response **must not** be a streaming response.
- Response messages for collections **should** define a
  `string next_page_token` field, providing the user with a page token that may
  be used to retrieve the next page.
  - The field containing pagination results **should** be the first field in
    the message and have a field number of `1`. It **should** be a repeated
    field containing a list of resources constituting a single page of results.
  - If the end of the collection has been reached, the `next_page_token` field
    **must** be empty. This is the _only_ way to communicate
    "end-of-collection" to users.
  - If the end of the collection has not been reached (or if the API can not
    determine in time), the API **must** provide a `next_page_token`.
- Response messages for collections **may** provide an `int32 total_size`
  field, providing the user with the total number of items in the list.
  - This total **may** be an estimate (but the API **should** explicitly
    document that).

### Skipping results

The request definition for a paginated operation **may** define an `int32 skip`
field to allow the user to skip results.

The `skip` value **must** refer to the number of individual resources to skip,
not the number of pages.

For example:

- A request with no page token and a `skip` value of `30` returns a single page
  of results starting with the 31st result.
- A request with a page token corresponding to the 51st result (because the
  first 50 results were returned on the first page) and a `skip` value of `30`
  returns a single page of results starting with the 81st result.

If a `skip` value is provided that cannot be fulfilled e.g. due to latency of
querying a massive data set, the response **must** be `200 OK` with an empty
result set. If it is _known_ to put the cursor beyond the total size of the
collection, the response **must not** include a `next_page_token`.

### Opacity

Page tokens provided by APIs **must** be opaque (but URL-safe) strings, and
**must not** be user-parseable. This is because if users are able to
deconstruct these, _they will do so_. This effectively makes the implementation
details of your API's pagination become part of the API surface, and it becomes
impossible to update those details without breaking users.

**Warning:** Base-64 encoding an otherwise-transparent page token is **not** a
sufficient obfuscation mechanism.

For page tokens which do not need to be stored in a database, and which do not
contain sensitive data, an API **may** obfuscate the page token by defining an
internal protocol buffer message with any data needed, and send the serialized
proto, base-64 encoded.

Page tokens **must** be limited to providing an indication of where to continue
the pagination process only. They **must not** provide any form of
authorization to the underlying resources, and authorization **must** be
performed on the request as with any other regardless of the presence of a page
token.

### Expiring page tokens

Many APIs store page tokens in a database internally. In this situation, APIs
**may** expire page tokens a reasonable time after they have been sent, in
order not to needlessly store large amounts of data that is unlikely to be
used. It is not necessary to document this behavior.

**Note:** While a reasonable time may vary between APIs, a good rule of thumb
is three days.

## Backwards compatibility

Adding pagination to an existing RPC is a backwards-incompatible change. This
may seem strange; adding fields to proto messages is generally backwards
compatible. However, this change is _behaviorally_ incompatible.

Consider a user whose collection has 75 resources, and who has already written
and deployed code. If the API later adds pagination fields, and sets the
default to 50, then that user's code breaks; it was getting all resources, and
now is only getting the first 50 (and does not know to advance pagination).
Even if the API set a higher default limit, such as 100, the user's collection
could grow, and _then_ the code would break.

Additionally, [client libraries implement automatic
pagination](https://google.aip.dev/client-libraries/4233), typically representing paginated
RPCs using different method signatures to unpaginated ones. This means that
adding pagination to a previously-unpaginated method causes a breaking change
in those libraries.

For this reason, it is important to always add pagination to RPCs returning
collections _up front_; they are consistently important, and they can not be
added later without causing problems for existing users.

**Warning:** This also entails that, in addition to presenting the pagination
fields, they **must** be _actually implemented_ with a non-infinite default
value. Implementing an in-memory version (which might fetch everything then
paginate) is reasonable for initially-small collections.

[list]: ./0132.md

## Rationale

### Degraded `skip` response

Large collections, complex queries, and globally distributed data can all
contribute to a paginated method being unable to quickly or confidently fulfill
a given `skip` request. Backend queries can timeout, data collation can take
time, and the end user experience need not suffer as a result. In such cases,
the pagination interface can be leveraged to keep the client engaged by
providing a `next_page_token`, while the service collects an appropriate result.
When the service has definitively determined that the requested `skip` exceeds
the available results, the pagination interface is again applied and
`next_page_token` is omitted to signal the end of results.

## Changelog

- **2025-07-08**: Clarify degraded skip response guidance
- **2020-05-24**: Clarified that adding pagination breaks client
  libraries.
- **2020-05-13**: Added guidance for skipping results.
- **2020-08-24**: Clarified that responses are not streaming responses.
- **2020-06-24**: Clarified that page size is always optional for users.
- **2019-02-12**: Added guidance on the field being paginated over.
- **2019-08-01**: Changed the examples from "shelves" to "publishers", to
  present a better example of resource ownership.
- **2019-07-19**: Update the opacity requirement from "should" to "must".
~~~

**Standard 4**
~~~
[132] Standard methods: List
---
id: 132
state: approved
created: 2019-01-21
updated: 2022-06-02
placement:
  category: operations
  order: 20
---

# Standard methods: List

In many APIs, it is customary to make a `GET` request to a collection's URI
(for example, `/v1/publishers/1/books`) in order to retrieve a list of
resources, each of which lives within that collection.

Resource-oriented design ([AIP-121][]) honors this pattern through the `List`
method. These RPCs accept the parent collection (and potentially some other
parameters), and return a list of responses matching that input.

## Guidance

APIs **must** provide a `List` method for resources unless the resource is a
[singleton][]. The purpose of the `List` method is to return data from a finite
collection (generally singular unless the operation supports [reading across
collections][]).

List methods are specified using the following pattern:

```proto
rpc ListBooks(ListBooksRequest) returns (ListBooksResponse) {
  option (google.api.http) = {
    get: "/v1/{parent=publishers/*}/books"
  };
  option (google.api.method_signature) = "parent";
}
```

- The RPC's name **must** begin with the word `List`. The remainder of the RPC
  name **should** be the plural form of the resource being listed.
- The request and response messages **must** match the RPC name, with
  `Request` and `Response` suffixes.
- The HTTP verb **must** be `GET`.
- The collection whose resources are being listed **should** map to the URI
  path.
  - The collection's parent resource **should** be called `parent`, and
    **should** be the only variable in the URI path. All remaining parameters
    **should** map to URI query parameters.
  - The collection identifier (`books` in the above example) **must** be a
    literal string.
- The `body` key in the `google.api.http` annotation **must** be omitted.
- If the resource being listed is not a top-level resource, there **should**
  be exactly one `google.api.method_signature` annotation, with a value of
  `"parent"`. If the resource being listed is a top-level resource, there
  **should** be either no `google.api.method_signature` annotation, or exactly
  one `google.api.method_signature` annotation, with a value of `""`.

### Request message

List methods implement a common request message pattern:

```proto
message ListBooksRequest {
  // The parent, which owns this collection of books.
  // Format: publishers/{publisher}
  string parent = 1 [
    (google.api.field_behavior) = REQUIRED,
    (google.api.resource_reference) = {
      child_type: "library.googleapis.com/Book"
    }];

  // The maximum number of books to return. The service may return fewer than
  // this value.
  // If unspecified, at most 50 books will be returned.
  // The maximum value is 1000; values above 1000 will be coerced to 1000.
  int32 page_size = 2;

  // A page token, received from a previous `ListBooks` call.
  // Provide this to retrieve the subsequent page.
  //
  // When paginating, all other parameters provided to `ListBooks` must match
  // the call that provided the page token.
  string page_token = 3;
}
```

- A `parent` field **must** be included unless the resource being listed is a
  top-level resource. It **should** be called `parent`.
  - The field **should** be [annotated as required][aip-203].
  - The field **must** identify the [resource type][aip-123] of the resource
    being listed.
- The `page_size` and `page_token` fields, which support pagination, **must**
  be specified on all list request messages. For more information, see
  [AIP-158][].
  - The comment above the `page_size` field **should** document the maximum
    allowed value, as well as the default value if the field is omitted (or set
    to `0`). If preferred, the API **may** state that the server will use a
    sensible default. This default **may** change over time.
  - If a user provides a value greater than the maximum allowed value, the API
    **should** coerce the value to the maximum allowed.
  - If a user provides a negative or other invalid value, the API **must** send
    an `INVALID_ARGUMENT` error.
- The `page_token` field **must** be included on all list request messages.
- The request message **may** include fields for common design patterns
  relevant to list methods, such as `string filter` and `string order_by`.
- The request message **must not** contain any other required fields, and
  **should not** contain other optional fields except those described in this
  or another AIP.

**Note:** List methods **should** return the same results for any user that has
permission to make a successful List request on the collection. Search methods
are more relaxed on this.

### Response message

List methods implement a common response message pattern:

```proto
message ListBooksResponse {
  // The books from the specified publisher.
  repeated Book books = 1;

  // A token, which can be sent as `page_token` to retrieve the next page.
  // If this field is omitted, there are no subsequent pages.
  string next_page_token = 2;
}
```

- The response message **must** include one repeated field corresponding to the
  resources being returned, and **should not** include any other repeated
  fields unless described in another AIP (for example, AIP-217).
  - The response **should** usually include fully-populated resources unless
    there is a reason to return a partial response (see AIP-157).
- The `next_page_token` field, which supports pagination, **must** be included
  on all list response messages. It **must** be set if there are subsequent
  pages, and **must not** be set if the response represents the final page. For
  more information, see AIP-158.
- The message **may** include a `int32 total_size` (or `int64 total_size`)
  field with the number of items in the collection.
  - The value **may** be an estimate (the field **should** clearly document
    this if so).
  - If filtering is used, the `total_size` field **should** reflect the size of
    the collection _after_ the filter is applied.

### Ordering

`List` methods **may** allow clients to specify sorting order; if they do, the
request message **should** contain a `string order_by` field.

- Values **should** be a comma separated list of fields. For example:
  `"foo,bar"`.
- The default sorting order is ascending. To specify descending order for a
  field, users append a `" desc"` suffix; for example: `"foo desc, bar"`.
- Redundant space characters in the syntax are insignificant.
  `"foo, bar desc"`, `" foo , bar desc "`, and `"foo,bar desc"` are all
  equivalent.
- Subfields are specified with a `.` character, such as `foo.bar` or
  `address.street`.
- The resulting list order **should** be based on the field type's natural
  comparator e.g. numerics ordered numerically, strings ordered
  lexicographically, etc. However, APIs **may** choose to use a different
  ordering; if so, it **must** be documented in the `order_by` definition.
  - Furthermore, [well-known][] types, like `Timestamp` and `Duration` are
    compared as their representative type; `Timestamp` is compared as time e.g.
    before or after, `Duration` is compared as a quantity e.g. more or less.

<!-- TODO(#220): Add a reference to AIP-161 once it is written. -->

**Note:** Only include ordering if there is an established need to do so. It is
always possible to add ordering later, but removing it is a breaking change.

### Filtering

List methods **may** allow clients to specify filters; if they do, the request
message **should** contain a `string filter` field. Filtering is described in
more detail in AIP-160.

**Note:** Only include filtering if there is an established need to do so. It
is always possible to add filtering later, but removing it is a breaking
change.

### Soft-deleted resources

Some APIs need to "[soft delete][]" resources, marking them as deleted or
pending deletion (and optionally purging them later).

APIs that do this **should not** include deleted resources by default in list
requests. APIs with soft deletion of a resource **should** include a
`bool show_deleted` field in the list request that, if set, will cause
soft-deleted resources to be included.

### Errors

See [errors][], in particular [when to use PERMISSION_DENIED and
NOT_FOUND errors][permission-denied].

## Further reading

- For details on pagination, see [AIP-158](./0158.md).
- For listing across multiple parent collections, see [AIP-159](./0159.md).

[aip-121]: ./0121.md
[aip-123]: ./0123.md
[aip-157]: ./0157.md
[aip-158]: ./0158.md
[aip-203]: ./0203.md
[errors]: ./0193.md
[permission-denied]: ./0193.md#permission-denied
[reading across collections]: ./0159.md
[singleton]: ./0156.md
[soft delete]: ./0135.md#soft-delete
[well-known]: https://protobuf.dev/reference/protobuf/google.protobuf

## Changelog

- **2025-02-25**: Require documentation for ordering not matching field type
  with clarification on ordering of well-known types.
- **2023-03-22**: Fix guidance wording to mention AIP-159.
- **2023-03-17**: Align with AIP-122 and make Get a must.
- **2022-11-04**: Aggregated error guidance to AIP-193.
- **2022-06-02**: Changed suffix descriptions to eliminate superfluous "-".
- **2020-09-02**: Add link to the filtering AIP.
- **2020-08-14**: Added error guidance for permission denied cases.
- **2020-06-08**: Added guidance on returning the full resource.
- **2020-05-19**: Removed requirement to document ordering behavior.
- **2020-04-15**: Added guidance on List permissions.
- **2019-10-18**: Added guidance on annotations.
- **2019-08-01**: Changed the examples from "shelves" to "publishers", to
  present a better example of resource ownership.
- **2019-07-30**: Added guidance about documenting the ordering behavior.
- **2019-05-29**: Added an explicit prohibition on arbitrary fields in standard
  methods.
~~~

**Standard 5**
~~~
[4233] Automatic pagination
---
id: 4233
state: approved
created: 2018-06-22
---

# Automatic pagination

Many API responses, particularly to list and search methods, are paginated
([AIP-158][]). Users calling these methods are then required to implement their
own pagination logic, which is common boilerplate.

## Guidance

Client libraries **may** provide automatic resolution of pagination (meaning
that it performs requests in the background on an as-needed basis).

Pagination can be inferred for an RPC when _all_ of the following conditions
are met:

- The request message contains an `int32 page_size` field.
  - For APIs that predate [AIP-158][], a field named `max_results` and/or
    typed as `google.protobuf.UInt32Value` or `google.protobuf.Int32Value`
    are permissible alternatives.
- The request message contains a `string page_token` field.
- The response message contains a `string next_page_token` field.
- The response message contains one non-primitive `repeated` field.

Client library generators implementing this feature **must** ensure that it is
a backwards-compatible change to add client-side pagination functionality where
it was previously absent.

### Implementing pagination

For the client library to implement pagination (as defined by [AIP-158][]), it
**should** use the `next_page_token` value from the response message to
populate the `page_token` value of an otherwise-identical request message,
continuing indefinitely until the `next_page_token` value is empty.

**Important:** Client libraries that are implementing automatic resolution of
pagination should only perform requests for future pages on an as-needed basis,
and avoid greedily resolving potentially long and unnecessary result sets.

Client libraries that are implementing automatic pagination **must** still
provide access to the individual fields on the response message, in the usual
fashion.

**Note:** If the response message has more than one non-primitive `repeated`
field, the first one (in order of appearance in the file _and_ field number) is
used. If the first field by order of appearance in the message and the first
field by field number do not match, code generators that implement automatic
pagination **should** fail with an error.

[aip-158]: ../0158.md
~~~

---

## ② `generate_research_query` — gap-driven query (Opus, adaptive thinking)

Reads the requirement + retrieved standards, asks for what the standards DON'T cover:

~~~
Research external privacy, regulatory, and data-governance best practices for exposing a bulk customer list endpoint that returns personal data, focusing on gaps the company's pagination standards don't address: GDPR/CCPA data-minimization and purpose-limitation requirements for list responses (returning only necessary customer fields vs. full records, field-level redaction/masking, and role/scope-based field filtering), lawful-basis and consent considerations for bulk enumeration of customer PII, handling of data-subject rights (right-to-erasure and rectification) and how soft-deleted or suppressed/opted-out customers should appear or be excluded from paginated results, data-residency and cross-border transfer constraints when listing customers across regions, audit logging and anomaly/abuse detection for bulk PII access and scraping/enumeration attacks, and safe patterns for filtering, sorting, and searching on sensitive personal attributes (e.g., email, phone, name) without leaking information through query parameters or predictable ordering.
~~~

---

## ③ `deep_research` — Perplexity `sonar-deep-research` (LIVE)

Produced **91369 chars** of external research. This is **drafting fuel only** — it feeds `draft`/`revise` but is FIREWALLED from the judge (see the final section). Full output:

~~~
# Designing Privacy-Compliant Bulk Customer List APIs: Data Minimization, Governance, and Security Beyond Pagination

Exposing a bulk customer list endpoint that returns personally identifiable information (PII) raises a dense cluster of privacy, regulatory, security, and data-governance issues that are not addressed by conventional pagination standards alone. Pagination primarily mitigates performance and usability concerns by limiting the number of records per response, but it does not inherently constrain which fields are exposed, under what legal basis they are processed, how data-subject rights are honored, or how cross-border transfers, access logging, and abuse detection are handled. Drawing on contemporary research in GDPR and CCPA compliance, data minimization and purpose limitation, privacy engineering, and API security, this report argues that a privacy-compliant bulk customer list API must be engineered as a governed data-processing operation in its own right, not as a mere data-access convenience. It analyzes best practices for field-level redaction and role-based filtering, lawful-basis and consent management, representation of soft-deleted and opted-out customers, region-aware listing under data-residency constraints, and robust audit and anomaly detection to resist scraping and enumeration attacks. It further explores safe query, sorting, and search patterns on sensitive attributes such as email, phone, and name, showing how to avoid information leakage through query parameters and predictable ordering. The overarching conclusion is that data protection by design and default requires rethinking bulk list endpoint design as a central privacy and governance surface, embedding regulatory principles like data minimization and purpose limitation into the core API contract and runtime behavior, well beyond what standard pagination guidelines contemplate.[4][11][12]

## Regulatory And Governance Context For Bulk Customer List Endpoints

### Bulk List Endpoints As Regulated Data-Processing Operations

A bulk customer list endpoint that returns paginated sets of customer records is, in regulatory terms, a systematic processing operation over personal data rather than a neutral technical artifact.[4][11] Under the General Data Protection Regulation (GDPR), any operation performed on personal data, including collection, retrieval, consultation, disclosure by transmission, and alignment or combination, qualifies as processing and is subject to core principles such as lawfulness, fairness, transparency, purpose limitation, data minimization, accuracy, storage limitation, integrity, and confidentiality.[4][12] The California Consumer Privacy Act (CCPA) and its amendment, the CPRA, similarly regulate the collection, use, disclosure, and sale of personal information and provide rights to know, delete, and opt out of certain processing, including sharing for cross-context behavioral advertising. Even when a bulk customer list API is restricted to internal use or to trusted business partners, its design and operation can directly influence how much personal data is exposed per request, to whom, for which purposes, and with what residual risks of misuse or breach.

Existing pagination standards typically define parameters such as page size, page index, cursors, and ordering semantics, but they rarely embed notions of legal purpose, lawful basis, or user rights into the endpoint’s contract.[2][12] As a result, a paginated list API can become a de facto bulk export surface, allowing an authenticated client to iterate through the full population of customers and retrieve extensive personal data about each one. This is particularly problematic when the API returns full customer records by default, including identifiers, contact information, behavioral attributes, and possibly inferred or sensitive categories. In such cases, pagination functions merely as a throttling mechanism for throughput, not as a safeguard against over-collection or over-disclosure, leaving key regulatory expectations about limiting personal data “to what is necessary in relation to the purposes for which they are processed” unaddressed.[4][11]

From a data-governance perspective, bulk customer list endpoints also sit at the intersection of data cataloging, access control, and lifecycle management. Privacy engineering literature emphasizes that privacy and data protection requirements must be translated from legal texts and organizational policies into technical artifacts such as system architectures, API specifications, and runtime controls.[12][18] Frameworks like data protection by design and default (DPbD) require organizations to embed privacy safeguards throughout the system’s development and operation, including in seemingly routine functions like listing customers. The existence of a bulk listing capability creates obligations around documenting its purposes, conducting risk assessments, defining which roles and clients may use it, and monitoring its usage for signs of abuse or unintended data flows.[12][18] Without such governance, a customer list API can undermine carefully crafted access controls on more obvious “export” features, acting as an overlooked backdoor for mass personal data extraction.

### The Principle Of Data Protection By Design And Default

GDPR Article 25 enshrines the principle of data protection by design and by default, which mandates that controllers implement appropriate technical and organizational measures to integrate data protection into the processing activities and ensure that, by default, only personal data necessary for each specific purpose are processed.[12][18] Privacy and data protection by design literature underscores that this principle is not limited to cryptographic or anonymization techniques but encompasses the entire engineering process, including requirements elicitation, threat modeling, architectural decisions, and configuration of APIs and data flows.[12] When applied to bulk customer list endpoints, DPbD implies that the default behavior of the API should be privacy-preserving: it should limit the attributes returned, restrict which categories of users can access sensitive fields, and ensure that pagination cannot be easily weaponized for unrestricted enumeration.

Research on privacy engineering in domains such as domestic IoT illustrates how DPbD requires developers to understand the data life cycle, foresee potential privacy harms, and use design patterns that prevent over-collection and over-sharing.[18] Just as IoT systems must be architected to avoid continuous, unnecessary collection of sensor data about household occupants, customer-facing platforms must avoid exposing more personal data than required for legitimate business operations when listing customers in bulk. This design orientation includes the use of privacy-enhancing technologies (PETs), but also more mundane controls such as field-level masking, internal role segregation, and purpose-bound API contracts.[12][18] A bulk customer list endpoint thus becomes a focal point for applying DPbD principles, requiring careful examination of its necessity, scope, and safeguards relative to other ways of achieving the same operational goals.

### Transparency Obligations And API-Level Documentation

Transparency is a core GDPR principle that obliges controllers to provide data subjects with clear information about how their data are processed, including the purposes of processing, categories of data, recipients, and retention periods.[1][6] Translating these obligations into API design can be challenging, but recent work has explored using API specification frameworks like OpenAPI to annotate endpoints with privacy-relevant metadata. The TIRA framework, for example, proposes an OpenAPI extension and toolbox for capturing GDPR transparency information about RESTful services, such as which personal data fields are processed by an endpoint, for which purposes, and under which legal bases.[1] Integrating such annotations into a bulk customer list API would allow organizations to generate documentation that explicitly describes the privacy aspects of the endpoint, making it easier to assess compliance and communicate relevant information to data subjects or regulators.

Automated tools for checking the completeness of privacy policies also highlight the importance of aligning API functionality with the documented commitments about data processing.[6] If a privacy policy states that the organization does not share certain types of personal data with third parties, but a bulk customer list API allows external integrators to retrieve those fields in bulk, there is a mismatch that could be detected by policy-completeness checking tools and flagged for remediation.[6] Ensuring that the endpoints are transparently documented, both in API specifications and in privacy notices, is thus a key governance practice that complements technical controls like pagination, authentication, and encryption.

### Limitations Of Pagination As A Privacy Control

Pagination is often perceived as a way to reduce risk by limiting the number of records returned per request, but privacy engineering and regulatory analysis show that such a view is incomplete.[2][11][17] A paginated API that allows an authenticated client to call successive pages, with no meaningful constraints on which data fields can be accessed or how many total records can be retrieved over time, does not substantively reduce risk relative to an unpaginated bulk export. Attackers or over-privileged integrators can script sequential requests, slowly scraping the entire customer base, while defenders may gain little visibility into the cumulative data flows if logging focuses only on individual requests rather than aggregate patterns.[13][17]

The principle of data minimization is concerned with the overall amount and granularity of personal data processed over the full life cycle, not merely with per-request limits.[4][8] Research on data minimization in web APIs stresses that systems should incorporate configurable, per-query minimization mechanisms that decide which attributes to reveal based on the query’s purpose, the client’s role, and contextual policies.[2] Pagination parameters do not encode such logic. They operate orthogonally to questions like whether to include email addresses, phone numbers, or behavioral scores in the response. As a result, relying on pagination as a privacy control can create a false sense of security, while critical risks like exposing full records, supporting sensitive attribute filtering, and failing to honor data-subject rights remain unmitigated.

## Data Minimization And Purpose Limitation In Paginated List Responses

### Legal Foundations Of Data Minimization And Purpose Limitation

Under GDPR Article 5(1)(c), personal data must be “adequate, relevant, and limited to what is necessary in relation to the purposes for which they are processed,” embodying the principle of data minimization.[4][11] Article 5(1)(b) further specifies that data must be collected for specified, explicit, and legitimate purposes and not further processed in a manner incompatible with those purposes, expressing the principle of purpose limitation.[4][11] These principles are central to evaluating bulk customer list endpoints, which often represent secondary uses of customer data beyond the original collection context. For instance, data initially collected to fulfill an order might later be used for analytics or marketing, and a customer list API that exposes those data in bulk can enable such secondary uses at scale.

Legal and computational scholarship has highlighted that operationalizing data minimization and purpose limitation requires bridging the gap between abstract principles and concrete implementation choices.[4][11][12] For personalization systems, researchers have examined how to structure algorithms and data flows so that only minimal data necessary for delivering a personalization effect are used, while respecting purpose constraints.[4] Similar reasoning applies to bulk listing: the question becomes which fields in a customer record are truly necessary for the specific operational purposes served by the endpoint, and whether returning the full record by default constitutes excessive processing. Purpose limitation requires that the endpoint’s usage be clearly tied to defined purposes such as customer support, invoicing, or regulatory reporting, and that the combination of fields exposed per request be justified against those purposes.

Reviving purpose limitation in data-driven systems has been recognized as particularly challenging in environments where data are routinely repurposed and analyzed for new insights.[11] Bulk APIs that provide easy access to comprehensive customer data exacerbate this challenge, because they lower the friction for developers or partners to reuse data for purposes not originally envisioned, such as targeted marketing or risk scoring. A privacy-compliant design must therefore interpret data minimization and purpose limitation as constraints on the API’s scope: the endpoint should not expose more attributes than are required for the specific, documented purposes of the clients who are allowed to use it.[4][11]

### Configurable Per-Query Data Minimization For Web APIs

Technical work on configurable per-query data minimization for web APIs offers concrete guidance on how bulk customer list endpoints can implement data minimization in practice.[2] The proposed frameworks treat data minimization as a configurable policy attached to API operations, determining which attributes or records are disclosed in response to a given query based on contextual factors like the requester’s role, the declared purpose, and legal constraints.[2] In such systems, an API call is not a neutral data-retrieval action but a request that must be evaluated against minimization policies before a response is constructed.

For a paginated customer list endpoint, this implies that the default response format should not be a fixed “full customer record” schema. Instead, the system should support multiple views of the customer data, each aligned with a specific purpose and role, with minimization policies selecting the appropriate view at runtime.[2] For example, a customer-support role might receive identifiers and contact information, but not marketing segmentation scores or behavioral events. An analytics role might receive pseudonymized identifiers and aggregated attributes, but not raw emails or phone numbers. The per-query minimization framework can enforce that when a client requests a “customer list,” it only obtains the attributes configured for its view, regardless of the underlying database schema.

Such configurable minimization also extends to record-level decisions, such as excluding or masking records of customers who have opted out of certain uses or whose data are subject to erasure or restriction.[2][4] By embedding minimization logic into the API layer, rather than relying solely on downstream application code, organizations can achieve more systematic enforcement of privacy-by-design principles and reduce the likelihood that developers bypass minimization policies when building new features or integrations.[2][12] This is especially important for bulk endpoints, where a single misconfigured view can leak large volumes of sensitive data.

### Field-Level Redaction, Masking, And Role-Based Filtering

Privacy engineering practices frequently emphasize field-level controls such as redaction and masking as practical mechanisms for minimizing exposure of sensitive data while still supporting operational needs.[12][18] Field-level redaction refers to omitting certain attributes entirely from a response when they are not needed for the requester’s purpose, whereas masking involves partially obscuring values, such as showing only the last four digits of a phone number or email domain.[12] Role-based filtering ties these controls to the authorization model, ensuring that only users or clients with specific roles or scopes can access particular fields or see them in unmasked form.[12][17]

In a bulk customer list endpoint, field-level redaction and masking can be embedded into the serialization logic that generates paginated responses. Instead of returning raw personal data for every customer, the API can filter or transform attributes based on the authenticated role and declared purpose of the client. For example, a sales operations role might see customer names and company affiliations but not personal email addresses, which could be replaced with aliases or omitted altogether. A compliance role might be allowed to see full contact details, but such access should be tightly controlled and logged.[12][18] This approach contrasts sharply with pagination standards that treat each record as a homogeneous full representation and focus solely on how many records are returned per page.

Role-based filtering also facilitates the integration of privacy controls into microservice architectures. Research on hooking privacy techniques into gRPC-based microservice communication shows how privacy modules can intercept service calls, apply policy-based transformations to payloads, and enforce minimization and masking before data cross service boundaries.[3] Similar patterns can be applied to RESTful APIs and bulk listing operations: a privacy gateway can sit in front of the customer database, applying field-level policies based on metadata about the request and the downstream service.[3][12] This design aligns with DPbD by ensuring that privacy logic is not scattered across individual application components but is centralized and configurable, making it easier to audit and update in response to changing regulations or organizational policies.

### Purpose-Bound Views And Avoidance Of Function Creep

A central concern in purpose limitation is the risk of function creep, where data collected for one purpose gradually become used for unrelated purposes over time.[11][12] Bulk customer list endpoints can inadvertently facilitate function creep by exposing comprehensive customer profiles to a wide range of internal teams and external partners, allowing them to reuse the data for various analytics, targeting, or profiling tasks not originally envisaged. To mitigate this, organizations should design purpose-bound views of customer data, where each view corresponds to a specific, documented purpose, and the bulk listing endpoint is scoped to that view rather than to the full underlying schema.[4][11]

For instance, a “billing customer list” view might expose only identifiers, billing addresses, and invoice-related metadata, while a “support customer list” view might include contact information and product usage details but omit financial data. An “analytics customer list” view could be aggregated or pseudonymized, enabling statistical analysis without revealing directly identifiable attributes.[4][8] By configuring the bulk endpoint to operate on these purpose-bound views, and linking access policies to roles and scopes, organizations can more credibly argue that they respect purpose limitation and minimize data exposure.[4][11] This approach also helps prevent incremental expansion of the endpoint’s payload, such as adding new sensitive attributes for convenience, because such changes would need to be justified for each view and aligned with documented purposes.

Research on data minimization in machine learning underscores that minimization is not merely about shrinking datasets but about selecting features that are necessary and proportionate to the intended task.[8] Analogously, choosing which fields to expose in a customer list response requires task-specific rationale: if the endpoint’s purpose is to allow customer support agents to look up customers by name or ticket history, exposing marketing propensity scores or inferred health-related data would be disproportionate and potentially unlawful.[4][8] Purpose-bound views operationalize this reasoning at the API layer, constraining the set of attributes available for each operational context.

### Comparative Summary Of Data Minimization Approaches

To clarify how various data minimization approaches apply to bulk customer list endpoints, it is helpful to compare them along key dimensions such as granularity, configurability, and alignment with purpose limitation. The following table summarizes several approaches discussed above.

| Minimization Approach                    | Granularity Of Control       | Typical Implementation Mechanism                  | Alignment With Purpose Limitation                        | Applicability To Bulk Customer List APIs                 |
|-----------------------------------------|------------------------------|---------------------------------------------------|----------------------------------------------------------|----------------------------------------------------------|
| Fixed reduced schema                    | Record-level, coarse         | Design endpoint to return a minimal subset of fields | Partially aligned; may still expose data irrelevant to specific purposes | Simple but inflexible; can under- or over-disclose depending on use case |
| Role-based field filtering              | Field-level, medium          | Authorization layer determines fields per role    | Strongly aligned; different roles receive purpose-specific views | Highly relevant; supports differentiated list responses per client type  |
| Per-query configurable minimization     | Field- and record-level, fine | Policy engine evaluates each query and applies minimization | Strong alignment when policies encode purpose constraints | Ideal for complex environments with many roles and purposes             |
| Masking and pseudonymization            | Field-level transformation   | Serialization logic applies masks or pseudonyms   | Supports purpose limitation by reducing identifiability  | Useful for analytics and logging; may not suffice for highly sensitive fields |
| Purpose-bound data views                | Schema-level, contextual     | Separate logical views or APIs per purpose        | Explicitly aligned; each view is tied to a documented purpose | Strong pattern; prevents function creep by design                        |

As the table indicates, merely adopting a fixed reduced schema, such as omitting addresses but still returning names and emails, provides limited assurance that data minimization and purpose limitation are truly respected.[4][11] More robust approaches combine role-based field filtering, per-query configurable minimization, and purpose-bound views, enabling fine-grained control over which attributes appear in paginated customer lists and under what circumstances.[2][4][8] Masking and pseudonymization complement these patterns but do not replace the need to justify the selection of fields in light of specific purposes and legal bases.[8][12]

## Lawful Basis, Consent, And Data-Subject Rights In Bulk Enumeration Of Customer PII

### Lawful Basis For Bulk List Processing Under GDPR

GDPR requires that every processing operation, including the provision of data via APIs, be grounded in a lawful basis such as consent, contract, legal obligation, vital interests, public task, or legitimate interests.[4][11] Bulk customer list endpoints, even when internal, must be tied to one or more of these bases. For example, retrieving customers in bulk for invoicing or support operations may rely on the “contract” basis, as the processing is necessary for the performance of a contract with the data subject. Using bulk lists for internal analytics might rely on legitimate interests, subject to balancing tests and safeguards, while sharing customer lists with third-party marketers could require explicit consent or risk violating purpose limitation and lawfulness requirements.[4][11]

Legal and technical analyses emphasize that lawful basis is not simply a checkbox but a substantive constraint on processing design.[4][12] Bulk enumeration is particularly sensitive because it enables organizations or partners to access large volumes of PII with minimal friction, amplifying the impact of any misalignment between actual uses and declared bases. For instance, if customers are told that their data will be used to fulfill orders but not for profiling, and yet a bulk customer list API exposes detailed behavioral attributes to a data science team for customer scoring, the processing may exceed its lawful basis.[11] Controllers should therefore map each bulk endpoint to specific processing activities described in records of processing and privacy notices, ensuring that the combination of fields, recipients, and purposes is consistent with the chosen lawful bases.[6][12]

Automation frameworks like the General Data Protection Runtime, which use information flow tracking to enforce GDPR compliance in existing applications, illustrate how technical systems can be configured to monitor data flows and verify that processing operations align with registered purposes and lawful bases.[5] Applying similar techniques to bulk list endpoints could involve tagging data elements with metadata about their permissible uses and ensuring that API operations that retrieve or transmit those elements are checked against the metadata before execution.[5][12] This would help prevent unauthorized secondary uses and provide evidence of due diligence in case of regulatory inquiries.

### Consent And Opt-Out Under GDPR And CCPA

Consent plays a distinct role under GDPR and related frameworks, particularly for processing activities such as direct marketing or certain categories of profiling, while CCPA introduces rights to opt out of “sale” or “sharing” of personal information for targeted advertising.[4][7][9] Bulk customer list endpoints can be used to share data with external partners or internal units for marketing or advertising purposes, making consent and opt-out status highly relevant to how records appear in paginated results. If customers have not consented to marketing, or have exercised their right to opt out of sale or sharing under CCPA, their records should not be included in bulk lists used for such purposes, or certain fields should be suppressed.[7][9]

Tools for data protection by design based on semantically modeled informed consent demonstrate how consent can be represented as structured data that drives automated compliance verification.[7][9] In such frameworks, consent is not treated as free-form text but as a set of machine-interpretable permissions and prohibitions, linked to data categories, purposes, and recipients.[7][9] Bulk customer list endpoints can leverage these models by applying consent filters at query time: customers whose consent does not cover the purposes associated with the endpoint, or who have revoked consent, can be excluded or have specific fields omitted. This strengthens compliance by preventing accidental use of data in ways that exceed consent or opt-out boundaries.

Under CCPA, businesses must also respect requests to delete personal information and to limit the use of sensitive personal information, as well as provide consumers with the ability to know what data are collected and shared.[7][18] Bulk listing capabilities can support these rights by enabling internal teams to identify and manage affected records, but they also pose risks if not properly filtered. For example, a bulk marketing list API that ignores CCPA deletion and opt-out flags could lead to continued use of data in targeted advertising despite consumers’ exercised rights. Therefore, consent and opt-out status should be treated as first-class filters in bulk endpoints, not as afterthoughts managed solely in downstream application logic.[7][9][18]

### Handling Right To Erasure And Rectification In Bulk Endpoints

Data-subject rights, especially the right to erasure (“right to be forgotten”) and the right to rectification, have direct implications for bulk customer list APIs.[4][11] Article 17 of GDPR grants data subjects the right to obtain the erasure of personal data concerning them under certain conditions, such as when data are no longer necessary for the purposes for which they were collected or when consent is withdrawn and no other lawful basis applies.[4][11] Article 16 grants the right to rectification of inaccurate personal data. These rights require controllers to adjust their databases and processing operations, including APIs, to ensure that erased or rectified data are reflected across all relevant endpoints.

In bulk listing contexts, erasure and rectification raise practical questions: should soft-deleted customers appear in paginated results? Should rectified data be immediately visible in the list? How should suppression or “do not contact” states be represented? Privacy engineering literature underscores that due diligence under DPbD includes designing systems to operationalize such rights, not merely updating records in isolation.[18] Soft-deletion patterns, where records are flagged as deleted but not removed from the database, may conflict with the spirit of the right to erasure if those records remain accessible through internal APIs beyond what is necessary for compliance or technical constraints.[12][18] Controllers should therefore define clear policies about whether soft-deleted records are included in bulk endpoints and, if included, in what transformed form.

Rectification, by contrast, implies that bulk endpoints should always return the most accurate and up-to-date data available, with mechanisms ensuring consistency in distributed systems.[4][11] If a customer updates their email address or corrects a spelling mistake in their name, the change should propagate to the list responses. This may require careful management of caching, indexing, and replication, as stale data in bulk listings could lead to misuse or violations of accuracy obligations. Tools for privacy policy completeness and data protection by design emphasize that systems must be able to demonstrate compliance with such rights, which implies traceability and auditability of changes visible through APIs.[6][7][9]

### Representing Suppressed, Opted-Out, And Deleted Customers

Different customer states—active, suppressed (e.g., marketing opt-out), soft-deleted, legally erased—must be considered in API design. The following table summarizes typical states and recommended representation strategies in bulk list endpoints, from a privacy and governance perspective.

| Customer State                             | Regulatory Context                         | Recommended Presence In Bulk List Responses          | Possible Representation Strategy                         |
|-------------------------------------------|--------------------------------------------|------------------------------------------------------|----------------------------------------------------------|
| Active, fully consented                   | Normal processing under lawful basis       | Included, with fields appropriate to purpose and role | Full or partial record, subject to minimization policies |
| Active, marketing opt-out (GDPR/CCPA)     | Consent/opt-out limits marketing/sharing   | Included only in non-marketing lists; excluded or masked in marketing bulk endpoints | Record present with marketing flags; marketing endpoints filter out or mask contact fields |
| Suppressed for specific channels          | Channel-specific consent/opt-out           | Included, but suppressed attributes masked           | Contact fields masked or flagged; operational teams use suppression flags internally |
| Soft-deleted (technical deletion)         | Internal lifecycle management              | Excluded from general operational endpoints; possibly visible in restricted compliance views | Record hidden from normal lists; special endpoint for compliance or audits |
| Legally erased under GDPR Art. 17         | Right to erasure exercised                 | Excluded from all bulk endpoints, except for irreversibly anonymized remnants if necessary | Record removed or irreversibly anonymized; suppression lists maintained without identifiable data |
| Rectified (data corrected)                | Right to rectification                     | Included, with corrected data                        | Bulk endpoints always reflect latest values; strong consistency mechanisms |

This comparative view illustrates that bulk listing behavior should be differentiated based on customer state, rather than treating all records uniformly.[4][7][11] Active customers with full consent can be listed according to minimization and purpose limitation rules, while those who have opted out of specific uses should be excluded from relevant bulk endpoints or have certain fields masked. Soft-deleted records should be carefully controlled to prevent unintended exposure, especially if soft deletion is used as a technical convenience rather than a compliance measure.[12][18] Records that have been legally erased should not appear in bulk APIs at all, except perhaps in aggregated statistics that do not allow re-identification.[4][11]

Automated DPbD tools demonstrate how modeled consent and customer state can drive compliance verification, suggesting that similar modeling could be used to generate tests or runtime checks ensuring that bulk endpoints respect exclusion and masking rules for suppressed or erased customers.[7][9] This moves the handling of data-subject rights from ad hoc code into governed policy-driven logic at the API layer.

### Cumulative Risk Of Bulk Enumeration And Lawfulness

Bulk enumeration, where a client iteratively retrieves pages until the entire customer base has been accessed, magnifies the consequences of any misalignment between lawful bases, purposes, consent, and data-subject rights. Even if each individual request appears lawful when judged in isolation, the cumulative effect of extracting large volumes of PII can tilt the processing into disproportionate territory, especially under legitimate interests where balancing tests must consider the intensity of processing.[4][8][11] Privacy scholarship on data-driven systems stresses that controllers must think in terms of entire data-processing operations, not just discrete technical actions.[11]

Therefore, organizations should not only define lawful bases for the existence of bulk endpoints but also consider imposing limits on how they can be used over time. For example, rate-limiting, quotas, and monitoring can be applied to ensure that clients do not repeatedly enumerate the full customer base without justification.[13][17] Combined with audit logging and anomaly detection, discussed below, such measures support a defensible claim that bulk listing is used proportionately and within lawful constraints, reducing the risk that the endpoint becomes a vehicle for excessive or unauthorized processing.[5][13][16]

## Handling Soft-Deleted, Suppressed, And Opted-Out Customers In Paginated Results

### Conceptual Distinctions Between Deletion, Suppression, And Opt-Out

From a privacy and governance standpoint, it is crucial to distinguish between deletion, suppression, and opt-out, as they carry different regulatory implications and suggest different technical handling in bulk endpoints.[4][11] Deletion can be purely technical (e.g., soft deletion, where a record remains in the database but is flagged as inactive) or legal, as in the exercise of the right to erasure, where the controller must remove or irreversibly anonymize the data. Suppression refers to restricting certain uses of data, such as marking a customer as “do not contact” for email marketing, while opt-out under CCPA typically concerns the sale or sharing of personal information for advertising purposes.[7][9]

Privacy engineering work emphasizes that data protection by design requires clear modeling of these states and their associated obligations, rather than conflating them in ad hoc flags.[12][18] For instance, a soft-deleted state may be necessary for technical reasons, such as preserving referential integrity or audit trails, but it should not be treated as equivalent to legal erasure. Similarly, suppression states may need to be respected in specific processing contexts without removing the data entirely from the system. Bulk customer list endpoints must interpret these states correctly when deciding whether and how to include a given customer in paginated results.

### Soft Deletion And The Right To Erasure

Soft deletion is a common pattern in software engineering, where records are marked as deleted without being removed from the database, often using a boolean flag or a deletion timestamp.[10][12] This allows systems to maintain historical data, recover mistakes, or preserve audit trails. However, privacy and data protection laws complicate this practice, particularly when data subjects exercise their right to erasure. Research bridging policy and engineering cautions that treating soft deletion as a substitute for actual erasure may be incompatible with GDPR’s requirement to delete personal data when there is no longer a lawful basis to retain it.[12][18]

In bulk customer list endpoints, soft-deleted records present a risk if the API continues to expose them to clients beyond what is necessary for technical or legal purposes. If a customer has requested erasure and been soft-deleted, but their record still appears in internal marketing or analytics lists, the organization may be violating their rights. Privacy engineering guidance suggests that, wherever possible, records subject to erasure should be fully removed or transformed into non-identifiable data, with residual references existing only in irreversibly anonymized logs or suppression lists that contain no direct identifiers.[12][18] When soft deletion is unavoidable, bulk endpoints should at least exclude such records from normal responses and restrict access to them to specialized compliance interfaces with strong safeguards.

Soft deletion also interacts with data minimization: retaining and exposing soft-deleted records in bulk lists expands the volume of personal data processed without a clear purpose, undermining minimization efforts.[4][8] Controllers should therefore treat soft-deleted data as outside the scope of ordinary bulk operations and ensure that the API layer enforces this boundary, rather than relying on developers to remember to filter out records manually in each integration.[2][10]

### Suppression And Opt-Out In Bulk Listing

Suppression and opt-out states, such as “do not email,” “do not call,” or “do not sell/share,” are central to respecting consent and CCPA rights but do not necessarily require deletion of the underlying record.[7][9] Indeed, suppression lists are often maintained precisely to avoid re-contacting or re-processing individuals who have opted out. Bulk customer list endpoints can play a dual role here: they can either be used for operational tasks where suppression must be respected (e.g., generating a campaign list that excludes opt-outs), or they can expose suppression flags themselves for downstream systems to apply appropriate filters.

DPbD tools based on semantically modeled consent show how suppression and opt-out states can be represented as structured attributes linked to specific purposes and channels.[7][9] A customer who has opted out of email marketing but not postal mail can have consent metadata reflecting that nuance, and bulk endpoints can apply filtering logic accordingly. For example, a “bulk email campaign customers” endpoint should only return customers whose consent metadata allows email marketing, excluding those with email suppression. Conversely, a “customer master list” endpoint used for regulatory reporting might include all customers, but downstream use of contact fields would still need to respect suppression flags.[7][9]

From a privacy and governance standpoint, the key is that suppression and opt-out states must be explicitly modeled and enforced at the bulk endpoint level when listing is tied to specific uses like marketing or sharing. If a bulk API is used by third parties for targeted advertising, it should not include customers who have opted out of sale or sharing under CCPA, nor should it include attributes beyond those necessary for the agreed purposes.[7][18] Failure to filter based on suppression and opt-out can lead to systematic rights violations, amplified by the mass nature of bulk enumeration.

### Internal Versus External Bulk Listing Contexts

The handling of soft-deleted, suppressed, and opted-out customers should also distinguish between internal and external bulk listing contexts. Internal endpoints used for strictly operational purposes, such as customer support or billing, may legitimately include records under certain suppression states, provided those states are respected in downstream actions. External endpoints exposed to partners or integrators, especially those used for marketing or analytics, warrant stricter exclusions, as they extend the processing beyond the controller’s internal sphere and can increase risks of misuse.[12][17]

Privacy engineering work on domestic IoT highlights that internal data flows are not automatically benign; controllers must still exercise due diligence and DPbD. However, it also recognizes that some internal uses may have stronger justifications and safeguards, allowing for nuanced treatment of data-subject states.[18] Applying a similar approach to customer list APIs involves classifying endpoints by context—internal operational, internal analytics, external integrations—and defining specific rules for including or excluding suppressed, soft-deleted, and erased records in each. Bulk enumeration for external contexts should be minimized; where necessary, it should rely on purpose-bound views with robust filtering based on consent and opt-out metadata.[4][7][12]

### Aligning Lifecycle States With Data Governance Policies

Effective handling of customer lifecycle states in bulk endpoints requires alignment between data governance policies, data models, and API design. Privacy and data protection by design literature emphasizes the importance of integrating legal requirements into engineering decisions through systematic tracing from policies to technical artifacts.[12] For customer lifecycle states, this means defining, at the policy level, what “deleted,” “erased,” “suppressed,” and “opted out” mean, and then encoding these definitions in data models and API behavior.

For example, a governance policy might state that “erased” customers must not be listed in any bulk API, except in irreversibly anonymized aggregate statistics, while “soft-deleted” customers may be retained in certain internal systems for fraud detection but excluded from operational lists.[12][18] “Suppressed” customers may appear in lists used for compliance reporting but not in lists used for marketing. These policy decisions should then be reflected in the filters and views implemented in bulk endpoints, ensuring that pagination does not simply operate over raw tables but over semantically governed datasets.[2][7][9]

Tools for automated compliance verification based on semantically modeled consent and DPbD can assist in validating whether the implemented API behavior matches the governance policies, by checking whether records with certain consent or lifecycle states appear in endpoints where they should not.[7][9] This supports a more robust, evidence-based approach to ensuring that bulk customer list APIs respect data-subject rights and lifecycle obligations.

## Data Residency And Cross-Border Transfer Constraints In Customer Listing

### Regulatory Frameworks For Cross-Border Data Transfers

Bulk customer list endpoints that aggregate customers across regions must contend with data residency and cross-border transfer constraints. GDPR regulates transfers of personal data to third countries or international organizations, requiring adequacy decisions, appropriate safeguards (such as standard contractual clauses), or specific derogations.[12][18] Similar requirements exist in other jurisdictions, including data localization mandates that restrict the movement of certain categories of data across borders. Bulk listing APIs that provide global views of customers can therefore represent cross-border transfers if they allow access from locations or systems outside the data’s original jurisdiction.

Privacy engineering for IoT and other domains underscores that DPbD must take into account where data are stored and processed, not merely how they are collected.[18] For customer lists, this means that the architecture of the API—whether it aggregates data from multiple regional databases into a central endpoint, or exposes region-specific endpoints—has regulatory implications. Controllers must ensure that bulk listing does not inadvertently bypass residency requirements, such as by enabling developers in one region to query detailed customer data from another region without appropriate transfer mechanisms.[12][18]

Cross-border transfer considerations also intersect with purpose limitation and data minimization. Even if transfers are legally permitted, controllers should limit the scope of data being transferred to what is necessary for the purposes served by the receiving system. Bulk customer list endpoints that indiscriminately expose full records from multiple regions can undermine efforts to minimize cross-border data flows.[4][11] Instead, architectures should be designed to localize data as much as possible and restrict global bulk listing to aggregated or pseudonymized views, when feasible.

### Region-Aware API Design And Pagination

One way to address data residency and cross-border constraints is to design region-aware bulk APIs that expose customer lists separately for each jurisdiction, with access controls tailored to local regulations. For example, a “EU customers list” endpoint might reside within EU infrastructure and be accessible only to systems and staff operating under EU data protection rules, while a “US customers list” endpoint serves US-based operations.[12][18] Pagination can then operate within each region-specific dataset, avoiding the need to aggregate all customers into a single global listing that crosses regulatory boundaries.

Privacy and data protection by design frameworks encourage such architectural decisions, framing them as part of DPbD rather than purely technical optimization.[12] By localizing bulk listing operations, organizations can limit the scope of cross-border transfers, simplify compliance with region-specific rights and obligations, and reduce attack surfaces by minimizing the exposure of comprehensive global customer data. Where cross-region access is necessary, controllers can design dedicated endpoints that provide restricted views, such as aggregated statistics or pseudonymized datasets, rather than full identifiable records.[8][18]

Region-aware design also has implications for pagination semantics. For instance, page indices or cursors should be scoped to regional datasets to prevent inference about the size or composition of customer populations in other regions. A global cursor that reveals the total number of customers worldwide might be considered sensitive in some contexts, especially if exposed to external clients. Minimizing metadata about global populations and focusing pagination on region-specific subsets supports both privacy and security objectives.[13][17]

### Data Localization And API Routing

Data localization requirements, which mandate that certain types of data be stored and processed within specific territories, can influence how bulk customer list endpoints are implemented. Privacy engineering literature suggests that controllers should route data-processing operations to appropriate locations to comply with such mandates.[18] For bulk listing, this may involve building routing logic that ensures queries for EU customers are served by EU-based infrastructure, queries for other regions by their respective infrastructure, and that cross-region aggregates are constructed using anonymized or pseudonymized data transferred under appropriate safeguards.[8][18]

API gateways and microservice architectures can be configured to enforce such routing rules. Research on hooking privacy techniques into gRPC-based microservice communication highlights how middleware can intercept calls, apply privacy policies, and direct traffic based on contextual factors such as jurisdiction.[3] In a similar vein, bulk listing requests can carry metadata indicating the requested region or allowed processing location, and the privacy gateway can route them to the correct regional service. This supports compliance with data localization while allowing controlled, purpose-bound access to customer lists.

Controllers must also document these routing and localization decisions in DPIAs and records of processing, as privacy engineering work emphasizes the importance of evidence for due diligence.[18] Bulk endpoints that ignore locality risks, such as a single global API accessible from anywhere and returning full records from all regions, may be harder to justify under localization statutes and cross-border transfer rules.

### Comparative View Of Regional Listing Strategies

The following table compares several strategies for listing customers across regions, highlighting their implications for data residency and privacy.

| Listing Strategy                         | Data Residency Characteristics                | Privacy And Compliance Implications                  | Typical Use Cases                                       |
|-----------------------------------------|-----------------------------------------------|------------------------------------------------------|--------------------------------------------------------|
| Single global bulk endpoint             | Centralized data, cross-border by default     | High cross-border exposure; complex compliance; increased risk of misuse | Global analytics; poorly governed external integrations |
| Region-specific bulk endpoints          | Data processed within each jurisdiction       | Better alignment with localization; easier to respect regional rights | Operational systems in each region; localized support  |
| Global aggregated endpoint (anonymized) | Aggregated or pseudonymized data across regions | Reduced identifiability; lower cross-border risk; supports analytics with minimization | Global reporting and analytics                         |
| Routed bulk endpoint with policy-based views | Dynamic routing based on requester’s region and role | Strong DPbD alignment; complex but flexible; supports diverse purposes | Large organizations with multi-region operations       |

As seen, single global bulk endpoints are the least privacy-friendly, while region-specific and aggregated endpoints support compliance and minimization more effectively.[12][18] Policy-based routing adds sophistication, enabling controllers to tailor the scope of data returned based on the requester’s jurisdiction and role, but requires mature governance and engineering capabilities.[3][12] Pagination standards should be adapted to each strategy, ensuring that the mechanics of listing—such as page boundaries, cursors, and sort orders—do not inadvertently leak information about cross-region data distributions or enable global enumeration that conflicts with residency constraints.[13][17]

## Security, Audit Logging, And Abuse Detection For Bulk PII Access

### Threat Landscape For Bulk Customer List APIs

Bulk customer list endpoints that expose PII are attractive targets for attackers seeking to harvest email addresses, phone numbers, and other identifiers for phishing, spam, credential stuffing, or identity theft. API security research and OWASP-informed studies highlight that APIs are often the most vulnerable points of attack in web applications, especially when authentication and authorization are misconfigured or when rate-limiting and monitoring are weak.[13][15][17] Attackers can exploit insecure APIs to perform scraping and enumeration, systematically iterating through pages or IDs to compile large datasets of personal information.

A survey of web application protection methods based on OWASP Top Ten vulnerabilities notes that common flaws such as broken authentication, sensitive data exposure, and insufficient logging and monitoring can be exploited through APIs as well as traditional web interfaces.[13][15] In cloud applications, API security studies have found that organizations often lack awareness of API-specific risks, leading to inadequate protection against threats like parameter tampering, injection attacks, and data exfiltration.[17] Bulk endpoints exacerbate these risks because they offer a structured, predictable interface for retrieving many records, making it easier for attackers to automate attacks and evade detection by mimicking legitimate usage patterns.

Recent work on security and privacy risks in the RapidAPI ecosystem illustrates how misconfigurations and weak access controls in API marketplaces can expose sensitive data at scale, even when individual endpoints appear benign.[16] Bulk listing capabilities in such ecosystems can become vectors for widespread data leakage if they are not carefully governed. Similarly, systematic reviews on detecting misuse of security APIs underscore that complexity and poor documentation can lead to unintentional vulnerabilities, suggesting that developers may misconfigure bulk list endpoints in ways that undermine security despite best intentions.[14]

### Audit Logging As A Backbone Of Accountability

Robust audit logging is a cornerstone of accountability in privacy and security engineering. For bulk customer list endpoints, audit logs should capture rich metadata about each request, including the client identity, authenticated user, roles or scopes, timestamps, query parameters, volumes of data returned, and contextual information such as the endpoint’s declared purpose.[5][13][17] Without such logging, organizations will struggle to reconstruct events in the case of suspected data breaches, regulatory inquiries, or internal misuse investigations.

The General Data Protection Runtime demonstrates how information flow tracking can be used to enforce transparent GDPR compliance by monitoring how personal data propagate through applications.[5] Applied to APIs, similar mechanisms could record data flows at the endpoint level, tracking which clients accessed specific types of personal data and how much data was retrieved over time.[5] This enables controllers to detect unusual patterns, such as a client suddenly requesting customer lists at a significantly higher frequency, or retrieving fields beyond what is typical for their role. It also supports the documentation of compliance, showing that data access is limited and monitored.

Privacy engineering literature emphasizes that logging should be designed with both security and privacy in mind, avoiding excessive collection of personal data in logs while still capturing enough information for meaningful analysis.[12][18] For bulk list endpoints, this may involve recording counts of records returned, identifiers of clients, and aggregated information about fields accessed, rather than logging full records. Logs should also be protected with access controls and retention policies, ensuring that they do not become a secondary risk vector for personal data leakage.[15][17]

### Anomaly Detection And Abuse Prevention

Given the potential for scraping and enumeration attacks against bulk customer list APIs, organizations should deploy anomaly detection and abuse prevention mechanisms. OWASP-guided studies note that insufficient logging and monitoring is a critical web vulnerability, and that organizations should implement behavior-based detection systems to identify suspicious activity.[13][15] API security research similarly highlights the importance of monitoring API usage patterns, including request rates, parameter combinations, and error responses, to detect misuse.[17]

Anomaly detection for bulk endpoints can involve statistical models that track baseline usage patterns per client or role and flag deviations, such as unusual spikes in page requests, atypical combinations of filters and sorting parameters, or attempts to access fields not normally used by the client.[13][17] Machine learning-based techniques surveyed in research on detecting misuse of security APIs could also be adapted to API usage logs, learning normal behavioral profiles and identifying anomalies that may indicate scraping or credential theft.[14] When suspicious activity is detected, automated responses such as rate-limiting, temporary blocking, or additional verification challenges can be triggered.

Abuse prevention also includes proactive design measures. For example, limiting the maximum page size, imposing quotas on total records retrievable per time period, and requiring justification or approvals for large-scale exports can discourage opportunistic scraping.[13][17] Combining these measures with data minimization ensures that, even if some enumeration occurs, the attacker retrieves fewer sensitive fields. However, such controls must be carefully calibrated to avoid hindering legitimate uses, such as batch operations needed for operational tasks. DPIAs and risk assessments can help determine appropriate thresholds and mitigation strategies.[18]

### Secure Design Patterns For Bulk PII Access

Secure design patterns for bulk PII APIs draw on OWASP guidelines and broader privacy engineering principles. Key elements include strong authentication and authorization, input validation for query parameters, secure transport (e.g., TLS), and defense against injection and other classic vulnerabilities.[13][15][17] For bulk customer list endpoints, these patterns should be coupled with privacy-specific controls like role-based field filtering, purpose-bound views, and consent-aware filtering.

Studies on developing secure web applications using OWASP guidelines show that applying these principles systematically, coupled with code auditing and penetration testing, can significantly improve security.[15] For bulk endpoints, organizations should conduct targeted penetration tests and code reviews focusing on the ability to enumerate records, exploit predictable identifiers, or bypass field-level controls. The survey on web application protection emphasizes that the most critical web vulnerabilities can manifest through APIs, underscoring the need for API-specific security testing.[13] API security in cloud applications similarly encourages the use of security tools and monitoring systems tailored to API traffic.[17]

Design patterns should also account for the possibility of misusing security APIs, as systematic reviews highlight that complex security libraries are often misused due to inadequate documentation or developer training.[14] If bulk endpoints rely on encryption, tokenization, or other security mechanisms, developers must be properly trained to configure them correctly. Privacy engineering for IoT emphasizes the importance of developer education and due diligence, suggesting that organizations should integrate security and privacy guidance into development workflows.[18] For bulk customer list APIs, this means documenting and enforcing patterns such as “never return full PII records by default,” “always apply role- and purpose-specific views,” and “log and monitor all bulk access events.”

### Comparative Table Of Logging And Detection Practices

To synthesize best practices for audit logging and anomaly detection in bulk PII endpoints, the following table compares several approaches.

| Practice                                  | Primary Goal                               | Data Captured                                | Privacy Considerations                         | Relevance To Bulk Customer List APIs           |
|------------------------------------------|--------------------------------------------|----------------------------------------------|-----------------------------------------------|------------------------------------------------|
| Per-request logging                      | Trace individual API calls                 | Client ID, user, endpoint, parameters, result size | Avoid logging full records; secure log storage | Essential baseline; supports incident triage   |
| Aggregate usage metrics                  | Monitor long-term patterns per client/role | Counts of requests, records, and fields accessed | Aggregation reduces identifiability           | Crucial for detecting enumeration and scraping |
| Information flow tracking                | Map data flows across services             | Data categories and recipients per operation | Must balance granularity and privacy          | Enables GDPR compliance analysis               |
| Behavior-based anomaly detection         | Detect suspicious usage patterns           | Features derived from logs and metrics       | Requires careful tuning to avoid false positives | Important for scraping and abuse detection     |
| Quotas and rate limits                   | Prevent excessive extraction               | Usage counters per client                    | May impact legitimate high-volume uses        | Strong deterrent; must be purpose-aware        |

Combining these practices supports both security and privacy objectives. Logging and metrics provide visibility into bulk access, while information flow tracking and anomaly detection enable controllers to identify misuse and document compliance.[5][13][17] Quotas and rate limits limit the damage that can be caused by compromised credentials or malicious clients, but should be tailored to the purposes and lawful bases associated with the endpoint, avoiding arbitrary constraints that hinder legitimate business operations.[18]

## Safe Filtering, Sorting, And Searching On Sensitive Personal Attributes

### Risks Of Naïve Query Designs On PII Attributes

Bulk customer list endpoints often provide filtering, sorting, and searching capabilities on attributes such as email, phone number, name, or customer ID, to support operational tasks like locating specific customers or generating segmented lists. However, naïve query designs on these attributes can leak sensitive information or facilitate enumeration. For example, allowing unauthenticated or broadly authorized clients to filter by email domain or perform prefix searches on email addresses can enable attackers to discover which email addresses exist in the system, aiding in targeted phishing.[13][17] Sorting by sensitive attributes, such as email or phone number, can reveal patterns or allow inferential attacks based on ordering.

API security literature notes that exposing too many filtering and sorting capabilities without proper access controls can amplify the impact of parameter tampering, injection attacks, and information disclosure vulnerabilities.[17] OWASP guidance similarly warns against overly permissive search interfaces that reveal detailed error messages or existence checks, which can be exploited for user enumeration.[13][15] In bulk APIs, these risks are multiplied, as attackers can retrieve large numbers of records per query and stitch together information across pages.

Privacy engineering principles add another layer of concern: filtering and sorting on sensitive attributes can constitute profiling or segmentation that may require specific lawful bases or consent.[4][11] For example, filtering customers by inferred health-related attributes or racial categories to target certain offers might violate non-discrimination norms and special-category data rules. Even basic contact attributes like email and phone can be sensitive in contexts where individuals expect limited sharing. Therefore, safe patterns for filtering, sorting, and searching must consider both security and privacy dimensions.

### Minimizing Exposure Through Query Design

To design safe filtering and searching mechanisms on sensitive attributes, organizations should apply the principle of minimization not only to the data returned but also to the query interface. Research on configurable per-query data minimization suggests that policies can govern which attributes are allowed as filters or sort keys for specific roles and purposes.[2] For instance, a support role might be permitted to search by email or phone to help customers, but external analytics integrators might be restricted to non-identifiable attributes like customer segments or anonymized IDs.

Designing safer query patterns can involve restricting search capabilities to exact matches rather than partial or pattern-based searches, reducing the ability to discover unknown identifiers. Instead of allowing “starts with” or “contains” filters on email addresses, the API can support exact lookup by email for authorized roles, with strict rate-limiting and logging.[13][17] Similarly, filtering by phone number might be limited to full numbers rather than prefixes, and sorting by sensitive attributes might be disabled or replaced with sorting by surrogate keys, such as internal IDs or timestamps. These measures reduce information leakage and enumeration possibilities while still supporting legitimate operational needs.

Privacy engineering literature also encourages the use of pseudonymization or tokenization to minimize exposure of raw identifiers.[8][12] Bulk endpoints can accept and return pseudonymous identifiers rather than raw emails or phone numbers, with the mapping maintained in a separate, well-protected system. When searching by email, the client might send the email to a dedicated lookup service that returns a pseudonymous customer key, which is then used to query the bulk list API. This decouples the direct exposure of email addresses from the bulk list, reducing the risk that those identifiers are harvested through the listing endpoint.[8][3]

### Preventing Information Leakage Through Ordering And Metadata

Predictable ordering and rich metadata in paginated responses can leak information about customers beyond what is strictly necessary. For example, if a bulk endpoint always orders customers by email or last name, an attacker who can influence the input data might infer whether a particular customer exists based on their position or the presence of gaps. Similarly, exposing total counts of customers per filter can reveal sensitive information, such as the number of customers in a specific region or segment.

API security research highlights that metadata in responses, such as error messages and counts, can be exploited for information disclosure if not carefully managed.[13][17] For bulk list endpoints, controllers should consider using ordering keys that are less sensitive, such as opaque internal IDs or registration dates, rather than PII attributes. This reduces the ability of attackers to infer attributes based on ordering. Counts and other metadata can be limited or aggregated, particularly in external endpoints, to avoid revealing detailed statistics about customer populations.

Privacy considerations also arise when ordering reflects categories that may be sensitive or discriminatory. Sorting customers by risk scores, health statuses, or racial categories in bulk listings, even internally, can encourage usage patterns that conflict with fairness and non-discrimination norms. Purpose limitation requires that such attributes be used only for justified purposes, and minimization suggests avoiding their exposure in generalized bulk listings. Therefore, designing bulk endpoints with neutral or operationally-driven ordering schemes, and restricting access to sensitive sort keys, aligns with privacy and ethical imperatives.[4][8][11]

### Example Pattern: Safe Email Search In Bulk Contexts

To illustrate safe filtering and search patterns, consider the common requirement to locate customers by email address in bulk contexts. A naïve implementation might allow any authenticated client to call a “customers list” endpoint with a query parameter `email` that filters by partial matches, returning paginated results with full customer records including emails. This design offers attackers the ability to enumerate emails by trying different prefixes or domains and harvest full records.

A safer pattern could involve the following elements. First, restrict email-based search to exact matches, not partial filters, and only for roles that genuinely need this capability, such as customer support. Second, implement email search as a separate endpoint, such as “customer lookup by email,” that returns a single customer record or a small subset, rather than as a filter on a bulk list. Third, ensure that email search requests are strongly authenticated, rate-limited, and logged, with anomaly detection applied to identify unusual query volumes.[13][17] Fourth, minimize the fields returned by the lookup endpoint, exposing only attributes necessary for the support task, not full profiles.[2][4]

Alternatively, the system can pseudonymize emails for bulk use. A mapping service converts emails to pseudonymous IDs, and bulk list endpoints accept and return those IDs instead of raw emails. The support workflow uses the mapping service to resolve emails to IDs, then queries the bulk list by ID. This design ensures that bulk endpoints do not directly expose emails, while still enabling operational searches under controlled circumstances.[3][8] Such patterns reflect both API security best practices and data minimization principles, showing that functionality and privacy can be reconciled through thoughtful architectural decisions.

### Comparative View Of Query Safety Measures

The following table compares several query design measures for protecting sensitive attributes in bulk list endpoints.

| Query Design Measure                     | Targeted Risk                            | Effects On Functionality                     | Privacy And Security Benefits                  |
|-----------------------------------------|-------------------------------------------|----------------------------------------------|----------------------------------------------|
| Restrict to exact-match filters         | Enumeration via partial searches          | Limits flexible search capabilities          | Reduces discovery of unknown identifiers; easier to monitor |
| Disable sorting on PII attributes       | Inference based on ordering               | May require alternative sort keys            | Prevents leakage of patterns; aligns with minimization      |
| Use pseudonymous identifiers            | Exposure of raw PII in queries and responses | Introduces mapping layer complexity          | Decouples bulk listing from direct PII exposure              |
| Limit metadata (counts, detailed errors)| Information disclosure via metadata       | Slightly reduces analytics on endpoints      | Prevents revealing sensitive population statistics           |
| Role- and purpose-based query restrictions | Misuse of filters for profiling           | Requires fine-grained access control         | Ensures sensitive queries only for justified contexts        |

These measures, when combined with robust authentication, authorization, logging, and rate-limiting, contribute to safe filtering, sorting, and searching on sensitive attributes in bulk APIs.[13][17] They operationalize privacy and security principles at the query interface level, complementing minimization and purpose-bound view design at the data layer.[2][4][8]

## Transparency, Consent Management, And Policy Completeness Around Bulk API Usage

### Documenting Bulk Endpoint Purposes And Behaviors

Transparency is not only about privacy policies but also about documenting API behaviors in ways that allow internal and external stakeholders to understand how personal data are processed. The TIRA framework demonstrates how API specifications like OpenAPI can be extended with privacy metadata describing data categories, purposes, and legal bases for each endpoint.[1] Applying such an approach to bulk customer list APIs would mean annotating the endpoint with information such as “returns identifiers and contact fields for active customers,” “purpose: customer support,” “legal basis: contract,” “region: EU,” and “excludes erased and opt-out records.”

Such documentation facilitates both internal governance and external communication. Internally, it helps developers, privacy officers, and security teams understand the intended use of the endpoint and identify potential misalignments with policy. Externally, if the API is exposed to partners, annotated specifications make the privacy characteristics explicit, enabling informed contractual arrangements and compliance checks.[1][12] Transparency also supports data-subject rights, as individuals can be informed about the existence of bulk processing operations and their general scope, even if they are not given technical details.

AI-enabled tools for completeness checking of privacy policies can further ensure that bulk endpoints are adequately reflected in organizational policies.[6] If a privacy policy describes certain processing activities but omits mention of systematic bulk listing for analytics or marketing, completeness checkers may flag gaps.[6] Organizations should therefore review their histories of data processing, including API usage, when drafting and updating privacy notices, ensuring that bulk listing is recognized as a distinct processing activity with specified purposes, lawful bases, and retention considerations.[6][18]

### Consent Modeling And Automated Enforcement

Consent management tools based on semantic modeling of consent highlight how structured representations can underpin automated enforcement of consent at the API layer.[7][9] In such systems, consent is captured as a set of statements like “customer X allows email advertising but not phone calls,” “customer Y consents to analytics but not personalized offers,” or “customer Z withdraws all marketing consent.” These statements are tied to data categories, purposes, and recipients, enabling automated reasoning about whether a given processing operation is allowed.[7][9]

Bulk customer list endpoints can integrate such consent models by querying a consent engine at runtime to determine whether each customer record may be included in the response, and which fields may be exposed for each purpose and client. For example, a bulk marketing list endpoint might pass its purpose identifier to the consent engine, which returns a filter specifying customers who have consented to that purpose, and field-level permissions specifying which attributes may be used.[7][9] The endpoint then constructs its paginated response accordingly. This approach supports fine-grained, dynamic enforcement of consent, including handling withdrawals, changes, and expirations, without requiring developers to hard-code complex logic.[7][9]

DPbD tools based on consent modeling also provide automated compliance verification, checking whether the system’s behavior matches the consent model.[7][9] Applying such verification to bulk endpoints can reveal discrepancies, such as records that appear in marketing lists despite opt-outs, or fields used in analytics despite consent limitations. Controllers can use these findings to adjust both policies and implementations, strengthening overall compliance.[7][18]

### Aligning Privacy Policies, API Specifications, And Actual Behavior

Privacy engineering scholarship consistently highlights the challenge of aligning legal texts, policies, and actual system behavior.[12][18] Bulk customer list endpoints are a microcosm of this challenge: they may be designed by developers to meet operational requirements, governed by internal access policies, and indirectly referenced in privacy notices, but misalignments can occur at each level. For instance, an API might return more fields than described in documentation, or policies might assume that opt-out states are respected even though the endpoint implementation does not enforce them.

To address this, organizations should adopt a holistic approach. Privacy policies should explicitly recognize bulk listing as a processing operation, describing general purposes like “internal analytics,” “customer support,” or “marketing list generation,” along with categories of data involved.[6][12] API specifications should incorporate privacy annotations, as proposed in TIRA, making clear which fields are returned and under what conditions.[1] Implementation should follow design patterns that embed consent models, minimization policies, and data-subject rights handling into the API logic.[2][7][9] Automated tools can then check privacy policy completeness and compliance, comparing textual commitments with technical behavior.[6][7]

Such alignment supports regulatory expectations for accountability and documentation. Controllers that can show consistent mapping from policies to API specifications to logs of actual usage are better positioned to defend their practices and respond to data-subject requests or supervisory authority inquiries.[5][12][18] Bulk customer list endpoints, given their potential impact on privacy, warrant particular attention in this alignment process.

## Organizational And Developer Practices: From Pagination Rules To Privacy-By-Design

### Developer Understanding Of Data Minimization And Its Challenges

Empirical research on software developers’ approaches to implementing data minimization reveals that developers often find it difficult to apply minimization principles when they are not fully aware of the potential of data they could collect at design time.[10] In a study of how developers implement data minimization when asked to do so, researchers found inconsistency in practices and a tendency to either over-collect data “just in case” or apply simplistic reductions that may not align with actual privacy requirements.[10] Bulk customer list endpoints, which are typically designed by developers under operational pressures, can reflect these challenges, resulting in endpoints that return full records by default or provide extensive filtering capabilities without considering privacy implications.

These findings underscore the importance of educating developers about regulatory principles like data minimization and purpose limitation, and providing them with concrete guidance and patterns for privacy-compliant design.[10][12] Simply instructing teams to “implement pagination” does not address the deeper question of which data should be exposed per page. Training and documentation should explain how to assess necessity in relation to purpose, how to design purpose-bound views, and how to implement field-level controls. Developers should also be made aware of data-subject rights and how API design can facilitate or hinder the exercise of those rights.

Privacy engineering literature suggests that bridging the gap between legal frameworks and engineering practice requires interdisciplinary collaboration and the use of translation artifacts such as privacy threat models, data-flow diagrams, and annotated API specifications.[12][18] Developers of bulk customer list endpoints should work with privacy officers, legal teams, and security experts to jointly define the endpoint’s scope, purposes, and constraints, rather than designing it purely from a functional perspective. This collaborative approach supports DPbD and reduces the likelihood that endpoints become privacy liabilities.

### Integrating Privacy Engineering Into Development Processes

Privacy engineering for domestic IoT systems highlights the importance of integrating privacy considerations into each stage of the development process, rather than treating them as post-hoc additions.[18] Applying similar principles to bulk customer list APIs involves incorporating privacy requirements into user stories and specifications, performing DPIAs or privacy risk assessments for bulk listing functionality, and embedding privacy checks into code reviews and testing.

DPIAs, mandated by GDPR for high-risk processing, can be used to assess the risks associated with bulk customer listing, especially when endpoints expose sensitive data or are accessible to external partners.[18] DPIAs should consider the volume and nature of data exposed, potential impacts of misuse or breach, mitigations such as minimization and consent enforcement, and residual risks. Findings can inform decisions about endpoint design, such as limiting fields, restricting access, or requiring additional safeguards for external clients.

Development processes should also incorporate privacy-specific metrics and tests. For example, test suites can include checks that bulk endpoints do not return suppressed or erased records, that field-level filtering aligns with role assignments, and that query interfaces do not support unauthorized filtering on sensitive attributes.[7][9][10] Code reviews can examine whether developers have used secure and privacy-friendly libraries correctly, addressing risks identified in systematic reviews of security API misuse.[14] Continuous integration pipelines might include automated compliance checks based on DPbD tools and consent models.[7][9]

### From Pagination Standards To Comprehensive Bulk Endpoint Governance

Many organizations have well-established pagination standards, specifying supported pagination styles (offset vs. cursor), maximum page sizes, and behaviors for edge cases. While these standards are useful for consistency and performance, they often ignore privacy and governance considerations. To evolve from pagination-only guidance to comprehensive bulk endpoint governance, organizations should develop policies and patterns that address the full spectrum of issues discussed in this report.

Such governance could include standardized rules about which types of bulk endpoints are allowed, under what conditions, and with which field-level controls. For example, policies might state that no external bulk endpoint may return full PII records; that internal bulk endpoints must be tied to specific purposes and lawful bases; that consent and suppression states must be enforced at the API layer; and that all bulk access must be logged and monitored.[4][7][12] Pagination policies can then be updated to reference these privacy requirements, emphasizing that pagination alone is insufficient and that each endpoint must undergo privacy review.

Organizational governance structures, such as data protection committees or privacy steering groups, can oversee bulk endpoint design, approving new endpoints and reviewing existing ones for compliance. Privacy champions within development teams can promote best practices and act as points of contact for privacy-related questions. Over time, this governance can be codified into design patterns, templates, and reusable components, making it easier for developers to build bulk APIs that satisfy both functional and privacy demands.[12][18]

### Comparative View Of Organizational Practices

The following table compares organizational practices related to bulk endpoints, highlighting their maturity and impact on privacy compliance.

| Organizational Practice                      | Description                                    | Maturity Level            | Privacy Impact                                      |
|---------------------------------------------|-----------------------------------------------|---------------------------|-----------------------------------------------------|
| Pagination-only standards                    | Define page size and mechanics without privacy | Basic                     | Limited; risks remain unaddressed                   |
| Ad hoc endpoint-specific privacy reviews     | Individual developers consult privacy team     | Intermediate              | Dependent on individual initiative; inconsistent    |
| Formal bulk endpoint governance framework    | Policies, patterns, and review processes       | Advanced                  | Strong alignment with DPbD and regulatory norms     |
| Integrated privacy engineering in SDLC       | Privacy requirements and tests in development  | Advanced                  | Systematic compliance; supports continuous improvement |
| Automated compliance verification for APIs   | Tools check endpoints against consent and policies | Cutting-edge              | High assurance; supports scalable governance        |

Moving from pagination-only standards to integrated privacy engineering requires organizational commitment and investment in processes, tools, and training.[10][12][18] Given the centrality of bulk customer list endpoints to many business operations, such investment is warranted to mitigate regulatory, reputational, and security risks.

## Conclusion

Bulk customer list endpoints that return personal data are far more than technical conveniences; they are regulated data-processing operations with significant implications for privacy, security, and data governance. Traditional pagination standards, which focus on limiting the number of records per response and defining page navigation semantics, do not address core regulatory principles like data minimization and purpose limitation, nor do they ensure compliance with lawful bases, consent, data-subject rights, data residency constraints, or security requirements. As this report has shown, designing privacy-compliant bulk customer list APIs requires a holistic approach that integrates legal, organizational, and technical safeguards.

From a regulatory standpoint, bulk listing must be grounded in lawful bases and bound to explicit purposes, with data minimization guiding which fields and records are exposed per endpoint and per client.[4][11] Configurable per-query data minimization, purpose-bound views, and role-based field filtering provide concrete mechanisms to limit exposure and prevent function creep.[2][4][8] Field-level redaction, masking, and pseudonymization further reduce identifiability, while consent and opt-out models ensure that customers who have restricted certain uses do not appear in inappropriate lists.[7][9]

Data-subject rights, particularly erasure and rectification, demand careful handling of soft-deleted, suppressed, and opted-out customers. Soft deletion should not be treated as a compliance substitute for legal erasure, and bulk endpoints should exclude erased records from ordinary lists, reserving access to specialized, tightly controlled interfaces when necessary.[12][18] Suppression and opt-out states must be explicitly modeled and enforced at the endpoint level, especially for marketing and external integrations, to avoid systematic rights violations.[7][9]

Data residency and cross-border transfer constraints call for region-aware endpoint design, data localization, and careful routing of bulk listing operations.[12][18] Single global bulk endpoints pose high compliance and risk challenges, whereas region-specific and aggregated endpoints better align with localization and minimization requirements. Privacy-by-design architectures can leverage microservice gateways and routing logic to ensure that bulk listing occurs where and how it is permitted, with appropriate safeguards.

Security considerations are paramount for bulk PII APIs. Attackers can exploit bulk endpoints for scraping and enumeration, making robust authentication, authorization, rate-limiting, logging, and anomaly detection essential.[13][15][17] Information flow tracking and behavior-based detection can help identify misuse and support accountability.[5][14] Secure design patterns rooted in OWASP guidance and privacy engineering principles must be applied to bulk endpoints, including careful query design for filtering and searching on sensitive attributes.

Safe query patterns minimize exposure of PII in both responses and query interfaces. Restricting searches to exact matches, disabling sorting on sensitive attributes, using pseudonymous identifiers, and limiting metadata all reduce information leakage and enumeration risk.[2][8][13][17] These measures, when aligned with data minimization and purpose limitation, ensure that bulk endpoints support operational needs without creating unnecessary privacy and security vulnerabilities.

Transparency, consent management, and policy completeness are critical for aligning technical behavior with legal commitments. Annotated API specifications, comprehensive privacy policies, and automated completeness and compliance checking tools help ensure that bulk endpoints operate within declared purposes and lawful bases.[1][6][7][9] Organizational and developer practices must evolve beyond pagination-only standards, integrating privacy engineering into development processes and establishing formal governance frameworks for bulk endpoints.[10][12][18]

In sum, the gaps in existing pagination standards are significant: they do not address which fields should be returned, under what conditions, how data-subject rights should shape representation of customers, how cross-border transfers should be controlled, how access should be logged and monitored for abuse, or how filtering and sorting on sensitive attributes should be constrained. Addressing these gaps requires treating bulk customer list endpoints as central privacy and governance surfaces, embedding data protection by design and default into their specification, implementation, and monitoring. Organizations that undertake this integration will not only reduce regulatory and security risks but also demonstrate a mature, accountable approach to managing personal data in modern API-driven ecosystems.[4][11][12][18]

---
Sources:
[1] https://arxiv.org/pdf/2106.06001.pdf
[2] https://arxiv.org/pdf/2203.09903.pdf
[3] http://arxiv.org/pdf/2404.05598.pdf
[4] https://arxiv.org/pdf/2005.13718.pdf
[5] https://dl.acm.org/doi/pdf/10.1145/3576915.3616604
[6] https://arxiv.org/pdf/2106.05688.pdf
[7] https://www.mdpi.com/1424-8220/22/7/2763/pdf
[8] http://arxiv.org/pdf/2405.19471.pdf
[9] https://pmc.ncbi.nlm.nih.gov/articles/PMC9002473/
[10] https://arxiv.org/ftp/arxiv/papers/1808/1808.01479.pdf
[11] https://arxiv.org/pdf/2101.06203.pdf
[12] https://arxiv.org/pdf/1501.03726.pdf
[13] https://www.techrxiv.org/articles/preprint/An_OWASP_Top_Ten_Driven_Survey_on_Web_Application_Protection_Methods/13265180/files/25545929.pdf
[14] https://arxiv.org/html/2306.08869v2
[15] https://ccsenet.org/journal/index.php/cis/article/download/4279/3726
[16] https://dl.acm.org/doi/pdf/10.1145/3658644.3690294
[17] https://publications.eai.eu/index.php/cs/article/download/3011/2609
[18] https://pmc.ncbi.nlm.nih.gov/articles/PMC6832666/
~~~

---

## ④ `draft` — initial spec, v0 (Sonnet · revision_count=0)

18077 chars, drafted from research + standards:

~~~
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
2. The request **MAY** include a `page_size` parameter (integer). Default is **50**; maximum is **200**. Values exceeding 200 **MUST** be silently coerced to 200. A value of `0` **MUST** be treated as the default (50). A negative value **MUST** return `400 Bad Request` (ACME-API-003 §2).
3. The request **MAY** include a `page_token` parameter (opaque `base64url` string). Omitting it begins iteration from the first page (ACME-API-003 §2).
4. The response **MUST** include `items[]` (array of customer objects) and `next_page_token` (string) (ACME-API-003 §3).
5. When the final page is reached, `next_page_token` **MUST** be an empty string `""` (ACME-API-003 §3).
6. `page_token` **MUST** be opaque to clients and **MUST NOT** encode PII or expose internal cursor offsets in any recoverable form (ACME-API-003 §4).
7. Page tokens **MUST** expire no later than **1 hour** after issuance. Presenting an expired token **MUST** return `400 Bad Request` with an appropriate error code (ACME-API-003 §5).
8. The endpoint **MAY** return fewer results than `page_size`, including zero results on a non-final page, without this indicating end-of-collection. End-of-collection is signalled **only** by an empty `next_page_token`.

### Customer Records

9. The response **MUST** exclude soft-deleted customers by default.
10. The response **MUST** return only active customers unless a future `show_deleted` parameter is introduced (deferred; see Open Questions).
11. Each item in `items[]` **MUST** include at minimum: `id`, `created_at`, `updated_at`. Additional fields are subject to the agreed response schema (see Data Model).

### Authentication and Authorization

12. The endpoint **MUST** require authentication. Unauthenticated requests **MUST** return `401 Unauthorized`.
13. The endpoint **MUST** enforce authorization. Callers without the required permission **MUST** receive `403 Forbidden`.

### Audit Logging

14. Every request to the endpoint **MUST** produce an audit log entry capturing: caller identity, timestamp, `page_size` requested, whether a `page_token` was supplied, and count of records returned. Full customer records **MUST NOT** be written to logs.

### Error Handling

15. An expired or structurally invalid `page_token` **MUST** return `400 Bad Request` with error code `INVALID_PAGE_TOKEN`.
16. A negative `page_size` **MUST** return `400 Bad Request` with error code `INVALID_ARGUMENT`.
17. Server errors **MUST** return `500 Internal Server Error` with a generic message; internal details **MUST NOT** be surfaced to clients.

---

## Non-Functional Requirements

1. **Latency:** p99 response time for a single page request (default page size) **SHOULD** be under 500 ms under normal load. *(Target; threshold to be confirmed — see Open Questions.)*
2. **Throughput:** The endpoint **MUST** be capable of handling concurrent requests from multiple authorized clients without data corruption or cursor collision.
3. **Token security:** Page token construction **MUST** use a server-side mechanism (e.g., encrypted or HMAC-signed internal state) sufficient to prevent clients from constructing or decoding tokens. Base64-encoding alone is explicitly insufficient per external research guidance and the opacity requirement of ACME-API-003 §4.
4. **Consistency:** Pagination **SHOULD** provide stable results within a single iteration session; records inserted or deleted mid-iteration **MAY** appear or be absent, but the cursor **MUST NOT** cause the server to crash or return an error solely due to concurrent data changes.
5. **Availability:** The endpoint **SHOULD** meet the service's existing SLA. *(Specific target to be confirmed — see Open Questions.)*
6. **Observability:** Request count, error rate, and p50/p99 latency **MUST** be emitted as metrics.
7. **Transport security:** All traffic **MUST** be served over TLS.

---

## API Sketch

### Request

```
GET /v1/customers
```

**Query Parameters**

| Parameter    | Type    | Required | Default | Constraints                              |
|--------------|---------|----------|---------|------------------------------------------|
| `page_size`  | integer | No       | 50      | 1–200; 0 treated as default; negative → 400 |
| `page_token` | string  | No       | —       | Opaque `base64url`; expires ≤ 1 hour after issuance (ACME-API-003) |

**Headers**

| Header          | Required | Notes                          |
|-----------------|----------|--------------------------------|
| `Authorization` | Yes      | Bearer token or equivalent     |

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

| HTTP Status | Error Code            | Condition                                      |
|-------------|-----------------------|------------------------------------------------|
| 400         | `INVALID_PAGE_TOKEN`  | Token expired or structurally invalid          |
| 400         | `INVALID_ARGUMENT`    | `page_size` is negative                        |
| 401         | `UNAUTHENTICATED`     | Missing or invalid authentication credential   |
| 403         | `PERMISSION_DENIED`   | Caller lacks required authorization            |
| 500         | `INTERNAL`            | Unexpected server error                        |

**Error Response Body**
```json
{
  "error": {
    "code": "INVALID_PAGE_TOKEN",
    "message": "The provided page_token is invalid or has expired."
  }
}
```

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

> **Note:** The response schema above is a minimal baseline. Field-level role-based filtering (e.g., suppressing `email` for certain caller roles) is identified as a privacy-relevant concern in external research but is **not** specified here as a ratified company rule. It is raised as an Open Question.

### Page Token (internal, never exposed in decoded form)

The token encodes enough server-side state to resume iteration (e.g., a reference to the last-seen cursor position). It **MUST NOT** contain PII or raw database offsets in any client-recoverable form (ACME-API-003 §4). The token **MUST** carry or reference its expiry time so the server can reject expired tokens.

### Audit Log Entry (internal)

| Field              | Type     | Notes                                      |
|--------------------|----------|--------------------------------------------|
| `timestamp`        | datetime | UTC                                        |
| `caller_identity`  | string   | Authenticated principal identifier         |
| `page_size`        | integer  | Value used for the request                 |
| `page_token_used`  | boolean  | Whether a continuation token was supplied  |
| `records_returned` | integer  | Count of items in the response             |
| `request_id`       | string   | Correlation ID for tracing                 |

Full customer records **MUST NOT** appear in audit log entries.

---

## Edge Cases

1. **Expired page token:** Client presents a token older than 1 hour. Server **MUST** return `400 INVALID_PAGE_TOKEN`. Client must restart iteration from the first page (ACME-API-003 §5).

2. **Tampered or malformed page token:** Token fails signature/decryption verification. Server **MUST** return `400 INVALID_PAGE_TOKEN`. No internal error detail is surfaced.

3. **`page_size` of 0:** Treated as default (50). No error returned.

4. **`page_size` exceeding 200:** Silently coerced to 200. No error returned. *(This matches ACME-API-003 §2 and the AIP-158 coercion pattern from external research.)*

5. **Negative `page_size`:** Returns `400 INVALID_ARGUMENT`.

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

4. Supplying `page_size=-1` returns HTTP 400 with error code `INVALID_ARGUMENT`. *(ACME-API-003 §2)*

5. Iterating through all pages using successive `next_page_token` values yields every active customer exactly once, with no duplicates and no omissions of records that existed before iteration began.

6. The final page of results has `next_page_token` equal to `""` (empty string). *(ACME-API-003 §3)*

7. A `page_token` presented more than 1 hour after issuance returns HTTP 400 with error code `INVALID_PAGE_TOKEN`. *(ACME-API-003 §5)*

8. A structurally invalid or tampered `page_token` returns HTTP 400 with error code `INVALID_PAGE_TOKEN`. *(ACME-API-003 §4)*

9. An unauthenticated request returns HTTP 401.

10. A request from an authenticated caller without the required permission returns HTTP 403.

11. Soft-deleted customers do not appear in any page of results under default parameters.

12. An empty customer table returns HTTP 200 with `items: []` and `next_page_token: ""`.

13. Every request produces an audit log entry containing caller identity, timestamp, page size, token-used flag, and record count. No customer PII appears in the log entry.

14. The decoded content of a `next_page_token` is not interpretable by a client (i.e., it is not plain JSON, a plain offset, or a plain record ID). *(ACME-API-003 §4)*

15. Metrics for request count, error rate, and p50/p99 latency are emitted and visible in the observability platform.

---

## Open Questions

| # | Question | Owner | Impact |
|---|----------|-------|--------|
| 1 | **Rate limiting and quotas:** Should per-client rate limits or total-records-per-session quotas be enforced on this endpoint to mitigate scraping risk? External research identifies enumeration as a meaningful threat for bulk customer endpoints, but no company standard currently governs this. | Platform Engineering / Security | Security, NFR |
| 2 | **Field-level role-based filtering:** External research strongly recommends suppressing sensitive fields (e.g., `email`) for certain caller roles. Is there a company standard governing field-level access control on list responses, or should a per-role response schema be defined for this endpoint? | Platform Engineering / Privacy | Data Model, Auth |
| 3 | **`show_deleted` parameter:** Should a `show_deleted=true` query parameter be supported to expose soft-deleted customers to privileged callers (e.g., compliance tooling)? If so, what authorization scope gates it? | Product / Legal | Functional Requirements |
| 4 | **Sorting:** Should the endpoint support an `order_by` parameter? AIP-132 (external research) notes sorting can be added later without a breaking change, but the default sort order (e.g., by `created_at` ascending, or by internal ID) must be defined and documented now to avoid implicit breaking changes later. | Product / Platform Engineering | API contract |
| 5 | **Total result count:** Should a `total_size` field be optionally returned (e.g., via a `Prefer: return=total-count` header)? External research cautions this is expensive and may become a performance liability at scale. No company standard currently addresses this. | Product / Platform Engineering | NFR, API contract |
| 6 | **Latency and availability SLA targets:** What are the agreed p99 latency and availability targets for this endpoint? The 500 ms p99 figure in the NFRs is a placeholder pending confirmation from Platform Engineering. | Platform Engineering | NFR |
| 7 | **Filtering on customer attributes:** Should the endpoint support a `filter` query parameter (e.g., by `status`, `created_at` range)? External research notes that filtering on PII attributes (email, phone) carries enumeration risk and requires careful design. This is deferred but should be decided before the endpoint is adopted broadly. | Product / Security | Functional Requirements |
| 8 | **Page token construction mechanism:** The specific cryptographic mechanism for token opacity (e.g., AES-GCM encryption, HMAC-signed payload) is not specified here. Which approved library or service must be used? Is there a company standard for token signing/encryption that applies? | Platform Engineering / Security | NFR, Security |
| 9 | **Consent and suppression filtering:** External research identifies that customers with certain opt-out or suppression states may need to be excluded from specific list contexts (e.g., marketing use cases). Is this endpoint intended for any use case where suppression state must be enforced at the API layer, or is that the responsibility of consuming clients? | Legal / Privacy | Functional Requirements |
| 10 | **Response schema versioning:** As additional fields are added to the customer object over time, how will backwards compatibility be managed? Is there an existing company standard for response schema evolution that applies here? | Platform Engineering | API contract |
~~~

---

## ⑤ `judge` — round 1 (Opus, structured output)

- **ungrounded (13):**
- Presenting an expired or structurally invalid page_token MUST return 400 with error code INVALID_PAGE_TOKEN (specific HTTP status 400 + error code naming not backed by any retrieved standard; ACME-API-003 §5 sets expiry but not the response contract)
- Negative page_size MUST return 400 Bad Request with error code INVALID_ARGUMENT (AIP-158 requires an INVALID_ARGUMENT error but does not mandate HTTP 400 as the wire status; ACME-API-003 is silent — the specific 400 mapping is ungrounded)
- The endpoint MUST require authentication; unauthenticated requests MUST return 401 Unauthorized (no retrieved standard governs authentication requirements or the 401 status)
- The endpoint MUST enforce authorization; callers without required permission MUST receive 403 Forbidden (no retrieved standard governs authorization or the 403 status; AIP-158 states page tokens must not provide authorization but does not define the endpoint's authZ contract or status codes)
- Every request MUST produce an audit log entry capturing caller identity, timestamp, page_size, token-used flag, and record count (no retrieved standard governs audit logging content or requirements)
- Full customer records MUST NOT be written to logs (no retrieved standard governs log data classification/redaction)
- Server errors MUST return 500 Internal Server Error with a generic message; internal details MUST NOT be surfaced (no retrieved standard governs error-response detail policy or the 500 contract)
- Error response body uses {error:{code,message}} shape (no retrieved standard defines the error response body schema)
- Page token construction MUST use a server-side encrypted or HMAC-signed mechanism (no retrieved standard mandates a specific token-signing/encryption mechanism; ACME-API-003 §4 requires opacity but not the crypto mechanism)
- All traffic MUST be served over TLS (no retrieved standard governs transport security)
- Request count, error rate, and p50/p99 latency MUST be emitted as metrics (no retrieved standard governs observability/metrics requirements)
- p99 response time SHOULD be under 500 ms (no retrieved standard sets latency thresholds; also flagged as placeholder in draft)
- Audit log entry MUST include a request_id correlation ID (no retrieved standard governs request identification/correlation IDs)

- **coverage_gaps (14)** — areas no standard governs → research-channel territory, NOT grounding failures:
- Authentication requirements and unauthenticated-response contract (401) — no company standard retrieved
- Authorization / permission model and permission-denied contract (403) — no company standard retrieved
- Audit logging: required fields, content, and PII-redaction in logs — no company standard retrieved
- Data classification / log redaction policy (what customer data may appear in logs) — no company standard retrieved
- Transport security (TLS) requirements — no company standard retrieved
- Observability / metrics emission requirements — no company standard retrieved
- Latency and availability SLA targets — no company standard retrieved
- Error-response body schema and error-code naming conventions (INVALID_PAGE_TOKEN, INTERNAL, etc.) and HTTP status mapping — no company standard retrieved
- Request identification / correlation ID (request_id) conventions — no company standard retrieved
- Rate limiting / quotas / anti-enumeration controls — no company standard retrieved (Open Question 1)
- Field-level role-based access control on response fields — no company standard retrieved (Open Question 2)
- Approved cryptographic mechanism/library for token signing or encryption — no company standard retrieved (Open Question 8)
- Consent / suppression-state filtering obligations — no company standard retrieved (Open Question 9)
- Response schema evolution / versioning policy — no company standard retrieved (Open Question 10)

- **grounded_map** — claim → the standard that backs it:
- `Endpoint MUST use cursor-based pagination; offset/page+limit prohibited` → **ACME-API-003**
- `page_size default is 50, maximum is 200; values >200 coerced to 200` → **ACME-API-003**
- `page_size 0 treated as default (50)` → **ACME-API-003**
- `page_token is an opaque base64url string` → **ACME-API-003**
- `Response MUST include items[] and next_page_token` → **ACME-API-003**
- `next_page_token MUST be empty string on final page` → **ACME-API-003**
- `page_token MUST be opaque and MUST NOT encode PII or expose internal offsets` → **ACME-API-003**
- `Page tokens MUST expire no later than 1 hour after issuance` → **ACME-API-003**
- `Endpoint MAY return fewer results than page_size, including zero on non-final page; end-of-collection signalled only by empty next_page_token` → **158**
- `Soft-deleted customers excluded from default results (show_deleted opt-in pattern)` → **132**
- `Negative page_size MUST return an INVALID_ARGUMENT error (400)` → **158**
- `Base64-encoding alone is insufficient obfuscation for page tokens; must not be client-parseable/interpretable` → **158**
- `Total result count deferred / avoid providing total_size` → **zalando-pagination**

- **judge_notes:**
~~~
The pagination convention claims are strongly grounded — nearly all HOW claims about cursor pagination, page_size default/max/coercion, page_size=0 handling, opaque base64url tokens, items[]/next_page_token, empty-string terminal token, PII exclusion from tokens, and 1-hour token expiry trace directly to ACME-API-003 (with AIP-158/132/zalando corroborating the fewer-results, soft-delete exclusion, negative-page_size-error, base64-insufficiency, and total-count guidance). The main grounding failures are in cross-cutting concerns the retrieved standards do not cover: the draft asserts specific auth (401/403), audit-logging content, log-redaction, TLS, metrics, latency thresholds, error-body schema/codes, and a token crypto mechanism as MUSTs without any backing retrieved standard. Note the distinction: AIP-158 backs 'INVALID_ARGUMENT error' for negative page_size but does NOT mandate the HTTP 400 wire mapping or the INVALID_PAGE_TOKEN naming, so those specific status/code contracts are ungrounded. The draft itself already routes most of these to Open Questions, which correctly correspond to coverage gaps for external/other research to fill. No claim contradicts a retrieved standard — all pagination values match ACME-API-003 exactly.
~~~

---

→ **route_after_judge** (pure Python): **`revise`**  _(not clean AND under the cap → revise)_

---

## ⑥ `revise` — revision 1 (Sonnet · revision_count=1)

Research-blind grounding repair: reads the flagged draft + standards only (NEVER research). Revised spec:

~~~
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
~~~

---

## ⑦ `judge` — round 2 (Opus, structured output)

- **ungrounded (0):**
_(none)_

- **coverage_gaps (12)** — areas no standard governs → research-channel territory, NOT grounding failures:
- Authentication requirements and the response contract (e.g. HTTP 401) for unauthenticated requests
- Authorization / permission model and the response contract (e.g. HTTP 403) for permission-denied requests
- Audit logging: whether entries are required, required fields/content, and PII-redaction / data-classification rules for log content
- Error-handling contract: HTTP status codes, error code names, and error response body schema for expired/invalid page_token, negative page_size, and server errors
- Transport security (TLS) requirements
- Observability / metrics emission requirements (request count, error rate, latency)
- Latency and availability SLA targets (p99 threshold, availability target)
- Rate limiting and per-client quotas for the endpoint
- Field-level role-based access control on list responses
- Request identification / correlation ID (request_id) conventions
- Cryptographic mechanism / approved library for achieving page-token opacity (signing/encryption standard)
- Response schema versioning / backwards-compatible field evolution standard

- **grounded_map** — claim → the standard that backs it:
- `Endpoint MUST use cursor-based pagination; offset-based (page+limit or numeric offsets) is PROHIBITED` → **ACME-API-003**
- `page_size default is 50, maximum is 200` → **ACME-API-003**
- `page_size values exceeding 200 MUST be coerced to 200` → **ACME-API-003**
- `page_size of 0 treated as default (50)` → **ACME-API-003**
- `Negative page_size MUST return an error` → **ACME-API-003**
- `page_token is an opaque base64url string; omitting it begins iteration from first page` → **ACME-API-003**
- `Response MUST include items[] and next_page_token` → **ACME-API-003**
- `When final page is reached, next_page_token MUST be an empty string` → **ACME-API-003**
- `page_token MUST be opaque to clients and MUST NOT encode PII or expose internal cursor offsets` → **ACME-API-003**
- `Page tokens MUST expire no later than 1 hour after issuance` → **ACME-API-003**
- `Endpoint MAY return fewer results than page_size, including zero on non-final page; end-of-collection signalled only by empty next_page_token` → **ACME-API-003**
- `Response MUST exclude soft-deleted customers by default` → **132**
- `Server must handle deleted cursor-anchor record gracefully / cursor deletions must not crash the server` → **ACME-API-003**

- **judge_notes:**
~~~
Nearly all pagination HOW claims trace cleanly to ACME-API-003 (cursor-based mandate, page_size 50/200, coercion, negative→error, opacity, no-PII, 1-hour expiry, items[]/next_page_token, empty-string terminal token). The soft-delete-excluded-by-default rule is grounded by AIP-132's soft-deleted-resources guidance. No convention claims contradict a retrieved standard and no ungrounded value claims were found — the draft has already flagged every non-pagination convention area (auth, authz, audit, errors, TLS, observability, rate limits, correlation IDs, token crypto, schema versioning, SLA) as explicit OPEN ITEMs / Open Questions rather than asserting values, so those become coverage gaps for the external research channel rather than grounding failures. The zalando and Google AIP pagination docs are on-topic reference material but the draft correctly cites ACME-API-003 for the specific values; note ACME-API-003's max of 200 differs from AIP-158's 1000, and the draft uses 200 (the company value), which is correct.
~~~

---

→ **route_after_judge** (pure Python): **`revise`**  _(not clean AND under the cap → revise)_

---

## ⑧ `revise` — revision 2 (Sonnet · revision_count=2)

Research-blind grounding repair: reads the flagged draft + standards only (NEVER research). Revised spec:

~~~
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
~~~

---

## ⑨ `judge` — round 3 (Opus, structured output)

- **ungrounded (0):**
_(none)_

- **coverage_gaps (13)** — areas no standard governs → research-channel territory, NOT grounding failures:
- Authentication requirements and the response contract (e.g. HTTP 401) for unauthenticated requests
- Authorization/permission model and the response contract (e.g. HTTP 403) for permission-denied requests
- Audit logging: whether requests must be logged, required fields, content, and PII-redaction/data-classification rules for log entries
- Error-handling contract: HTTP status codes, error-code names, and error response body schema for expired/invalid page tokens, negative page_size, auth failures, and server errors
- Transport security (TLS) requirements
- Observability/metrics emission requirements (request count, error rate, latency)
- Rate limiting / quotas for the endpoint
- Field-level role-based filtering / per-role response schema access control
- Request identification / correlation ID (request_id) conventions
- Latency and availability SLA targets
- Response schema versioning / evolution conventions
- Cryptographic mechanism for page token opacity (encryption/signing library or approved service)
- Consent/suppression-state enforcement at the API layer

- **grounded_map** — claim → the standard that backs it:
- `Endpoint MUST use cursor-based pagination; offset/page+limit prohibited` → **ACME-API-003**
- `page_size default is 50` → **ACME-API-003**
- `page_size maximum is 200` → **ACME-API-003**
- `page_size values exceeding 200 MUST be silently coerced to 200` → **ACME-API-003**
- `Negative page_size MUST return an error` → **132**
- `page_size of 0 treated as default (50)` → **ACME-API-003**
- `page_token is opaque base64url string` → **ACME-API-003**
- `Response MUST include items[] and next_page_token` → **ACME-API-003**
- `When final page reached, next_page_token MUST be empty string` → **ACME-API-003**
- `page_token MUST be opaque to clients and MUST NOT encode PII or expose internal cursor offsets` → **ACME-API-003**
- `Page tokens MUST expire no later than 1 hour after issuance` → **ACME-API-003**
- `Endpoint MAY return fewer results than page_size, including zero on a non-final page; end-of-collection signalled only by empty next_page_token` → **158**
- `Response MUST exclude soft-deleted customers by default unless a show_deleted parameter is introduced` → **132**
- `Token MUST NOT contain PII or raw database offsets in client-recoverable form` → **ACME-API-003**
- `Empty customer table returns 200 OK with items:[] and next_page_token:""` → **ACME-API-003**
- `Decoded content of next_page_token not interpretable by client (not plain JSON, offset, or record ID); base64 alone insufficient` → **158**

- **judge_notes:**
~~~
The draft is unusually disciplined: nearly every pagination HOW claim traces to a specific retrieved standard, and the values match. ACME-API-003 backs the page_size default (50), max (200), coercion-above-max, base64url opacity, items[]/next_page_token contract, empty-string end-of-collection signal, no-PII/no-offset token rule, and the 1-hour token expiry. AIP-132 backs the negative page_size -> error rule and the soft-delete exclusion default (show_deleted). AIP-158 backs the may-return-fewer/zero-on-non-final-page semantics and the base64-is-not-sufficient-obfuscation opacity rule.

Note: ACME-API-003 §5 states tokens MUST expire no later than 1 hour — this is STRICTER than AIP-158's "three days" rule-of-thumb; the draft correctly follows the company standard (ACME-API-003), so no conflict for grounding purposes.

No ungrounded claims found: the draft does not assert unsupported values, and every convention area not covered by a retrieved standard is explicitly flagged as an OPEN ITEM / Open Question rather than stated as a rule. Those flagged areas (auth, authz, audit logging, error-handling contract, TLS, observability, rate limits, field-level filtering, correlation IDs, SLAs, schema versioning, token crypto mechanism) are genuine coverage gaps for the external research channel — the retrieved standards are entirely silent on them. The provisional error table and illustrative audit/latency values are marked TBD/placeholder, so they are not graded as convention claims.
~~~

---

→ **route_after_judge** (pure Python): **`human_approval`**  _(clean OR revision cap reached → human)_

---

## ⑩ `human_approval` — HITL (`interrupt()`)

- surfaced to the human: draft + ungrounded + coverage_gaps + judge_notes + grounding_signal
- **human decision: `approve`** → `approved=True`

---

## ⑪ `finalize` — write to disk (no LLM, no tool)

- **final_output:** `/Users/andrew/Documents/Github/specforge/outputs/spec.md`

---

## OUTPUT — the delivered spec (approved, written to disk)

`/Users/andrew/Documents/Github/specforge/outputs/spec.md` — 23527 chars:

~~~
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
~~~

---

## Firewall (I1) — proven from the grading span

Every graph node receives the full state (so `research_context` appears in the `judge` node's *state*), but the actual grading is done in the nested `judge_node` span, which is fed ONLY `{draft, context_docs}`. Pulled from this trace:

```
judge_node grading-span inputs : ['draft', 'context_docs', 'grounding_matched', 'claim_candidates', 'claim_candidate_ids']
'research_context' in inputs?  : False   <-- False: the 91k-char research never enters grading
sentinel research_context_excluded : True
standards the judge DID grade on   : ['ACME-API-003', 'zalando-pagination', '158', '132', '4233']
```

_Ground, don't recall: external research shaped WHAT to build; only the retrieved company standards decided HOW it must behave._
