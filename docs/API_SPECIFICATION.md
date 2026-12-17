# API Specification

**Product:** Hybrid Scalable RAG Engine  
**Status:** Proposed for approval.  
**Style:** JSON over HTTPS, versioned under `/api/v1`. Streaming uses Server-Sent Events.  
**Auth:** Bearer session token. The organization is fixed on the session.

This specification is the contract for the first implementation. Handlers, persistence, and indexes are described in the architecture and database documents.

## 1. Conventions

### 1.1 Protocol

- Base path: `/api/v1`
- JSON requests and responses use `Content-Type: application/json; charset=utf-8`
- Timestamps are ISO-8601 UTC
- Identifiers are UUID strings
- Lists are paginated with `limit` (default 20, max 100) and `cursor` (opaque). Responses include `next_cursor` or `null`

### 1.2 Authentication

Protected routes require:

```http
Authorization: Bearer <session_token>
```

Missing or revoked credentials return `401`. A valid user who lacks a role returns `403`. The body does not include a different tenant’s existence. Unknown ids inside the caller’s organization return `404`.

Login selects an organization the user belongs to. There is no `X-Organization-Id` override in the first release. Switching organizations is `POST /auth/switch-organization`.

### 1.3 Errors

```json
{
  "error": {
    "code": "validation_error",
    "message": "dense_top_n exceeds the configured cap.",
    "request_id": "req_01j...",
    "details": [
      {"field": "dense_top_n", "issue": "greater_than_cap", "cap": 250}
    ]
  }
}
```

| HTTP | `code` | When |
|---|---|---|
| 400 | `validation_error` | Body or query fails schema or caps |
| 401 | `unauthenticated` | Missing or bad session |
| 403 | `forbidden` | Role is insufficient |
| 404 | `not_found` | Id is not visible in this organization |
| 409 | `conflict` | Duplicate name, illegal state transition, upload already finalized |
| 413 | `payload_too_large` | Object exceeds `max_upload_bytes` |
| 415 | `unsupported_media_type` | Content type is not in the allow list |
| 422 | `unprocessable` | Well-formed request the domain rejects (for example, query on a base with no published version) |
| 429 | `rate_limited` | Per-user or queue backpressure |
| 503 | `dependency_unavailable` | Required datastore timeout after retries; `details.stage` names the leg |

`request_id` is also returned as the `X-Request-Id` header. Clients may send `X-Request-Id`; the server uses it when it is a safe token, otherwise it generates one.

### 1.4 Idempotency

`POST` requests that create documents or start jobs accept `Idempotency-Key`. Replays with the same key, user, and body return the original response. Same key with a different body returns `409`.

## 2. Health

These routes are unauthenticated and return no tenant data.

### `GET /health`

Process is up.

```json
{"status": "ok"}
```

### `GET /ready`

Ready only if PostgreSQL and Redis broker respond within their timeouts. Qdrant and OpenSearch are reported as named checks. If either search engine is down, `status` is `degraded` and HTTP status is `503`, because this product’s query path is fail-closed.

```json
{
  "status": "ok",
  "checks": {
    "postgres": "ok",
    "redis": "ok",
    "qdrant": "ok",
    "opensearch": "ok"
  }
}
```

### `GET /metrics`

Prometheus text format. Not part of `/api/v1`. Restrict this port at the network layer. It is not a public product API.

## 3. Auth and identity

### `POST /api/v1/auth/register`

```json
{
  "email": "ada@example.com",
  "password": "a long passphrase",
  "display_name": "Ada",
  "organization_name": "Ada Labs"
}
```

Creates the user, an organization, and an owner membership. Returns a session.

Response `201`:

```json
{
  "token": "opaque",
  "expires_at": "2026-12-18T00:00:00Z",
  "user": {"id": "uuid", "email": "ada@example.com", "display_name": "Ada"},
  "organization": {"id": "uuid", "name": "Ada Labs", "role": "owner"}
}
```

### `POST /api/v1/auth/login`

```json
{"email": "ada@example.com", "password": "secret", "organization_id": "uuid"}
```

`organization_id` is optional when the user has one membership. If the user has several and the field is omitted, the response is `409` with `code: organization_required` and the list of organization ids and names the user belongs to. That list is not a user directory; it is limited to the caller’s memberships.

### `POST /api/v1/auth/switch-organization`

```json
{"organization_id": "uuid"}
```

Returns a new session and revokes the previous one.

### `POST /api/v1/auth/logout`

Revokes the current session. `204`.

### `GET /api/v1/me`

Returns the user, organization, and role for this session.

### `GET /api/v1/organizations/{organization_id}/members`

Admin or owner. Paginated memberships.

### `POST /api/v1/organizations/{organization_id}/members`

Admin or owner.

```json
{"email": "grace@example.com", "role": "member"}
```

The first release requires the email to already be a registered user. Invitations by mail are a later increment.

### `PATCH /api/v1/organizations/{organization_id}/members/{user_id}`

```json
{"role": "viewer"}
```

Owner role cannot be removed from the last owner (`409`).

## 4. Knowledge bases

Roles: viewer and above can read. Admin and owner can write.

### `POST /api/v1/knowledge-bases`

```json
{
  "name": "Support articles",
  "description": "Customer-facing guides",
  "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
  "embedding_dimension": 384,
  "reranker_model": "cross-encoder/ms-marco-MiniLM-L-6-v2",
  "chunk_strategy": "structure_window",
  "chunk_tokens": 400,
  "chunk_overlap": 80,
  "dense_top_n": 100,
  "bm25_top_n": 100,
  "final_top_k": 5,
  "rrf_k": 60,
  "context_token_budget": 2000,
  "generation_enabled": true
}
```

Omitted retrieval fields take the reference defaults above. Values above server caps return `400`. Response `201` is the knowledge base object, with `published_index_version: 0`.

### `GET /api/v1/knowledge-bases`

Paginated list for the session’s organization.

### `GET /api/v1/knowledge-bases/{knowledge_base_id}`

Returns settings, published version, document counts, and chunk counts by status. Counts are inventory. They are not a latency promise.

### `PATCH /api/v1/knowledge-bases/{knowledge_base_id}`

Partial update of description and **query-time** settings (`dense_top_n`, `bm25_top_n`, `final_top_k`, `rrf_k`, `context_token_budget`, `generation_enabled`, `reranker_model`).

Changing `embedding_model`, `embedding_dimension`, `chunk_strategy`, `chunk_tokens`, or `chunk_overlap` is rejected on this route with `409` and `code: reindex_required`. Those changes use the reindex endpoint so they cannot happen accidentally.

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/reindex`

Admin. Body:

```json
{
  "embedding_model": "sentence-transformers/all-MiniLM-L6-v2",
  "embedding_dimension": 384,
  "chunk_strategy": "structure_window",
  "chunk_tokens": 400,
  "chunk_overlap": 80,
  "confirm": true
}
```

`confirm` must be `true`. Starts a rebuild into the next index version. Queries keep using `published_index_version` until publish.

Response `202`:

```json
{"job_id": "uuid", "target_index_version": 2, "status": "queued"}
```

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/publish`

Admin. Body: `{"target_index_version": 2, "confirm": true}`.

Allowed only when every document targeted by that rebuild is `ready` or explicitly skipped, and chunk flags match. Flips `published_index_version`.

### `DELETE /api/v1/knowledge-bases/{knowledge_base_id}`

Admin. Body: `{"confirm": true}`. `202` with a purge job. The base disappears from list calls immediately (`status: archived` then deleted when cleanup finishes). In-flight queries may `404`.

## 5. Documents

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/documents`

Member or above. Declares an upload. Does not contain the file bytes.

```json
{
  "filename": "policy.pdf",
  "content_type": "application/pdf",
  "byte_size": 10485760,
  "checksum_sha256": "hex"
}
```

Response `201`:

```json
{
  "document": {
    "id": "uuid",
    "status": "pending_upload",
    "filename": "policy.pdf",
    "byte_size": 10485760
  },
  "upload": {
    "method": "PUT",
    "url": "https://minio.example/presigned",
    "headers": {"Content-Type": "application/pdf"},
    "expires_at": "2026-12-17T01:00:00Z"
  }
}
```

The client PUTs the bytes directly to object storage. The API never receives the full object on this path.

Allowed content types for the first release:

- `text/plain`
- `text/markdown`
- `text/html`
- `application/pdf`
- `application/vnd.openxmlformats-officedocument.wordprocessingml.document`

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/complete`

Member. Called after the PUT. The API checks object size and checksum, sets status to `uploaded`, and enqueues ingestion.

Response `202`:

```json
{"document_id": "uuid", "status": "uploaded", "job_id": "uuid"}
```

If the queue is over its cap, the document stays `pending_upload` or moves to a retryable error and the response is `429`. Bytes that already landed remain in object storage for a later complete retry.

### `GET /api/v1/knowledge-bases/{knowledge_base_id}/documents`

Paginated. Filters: `status`.

### `GET /api/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}`

Includes `status`, `error_stage`, `error_message`, `chunk_count`, `attempt_count`, `index_version`.

Chunk text is not included in the document list or detail by default. A separate chunk listing exists for debugging.

### `GET /api/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}/chunks`

Viewer. Paginated chunk metadata: `chunk_index`, `token_count`, `heading_path`, `page_start`, `page_end`. Query `include_text=true` returns text for viewers of that base. This route is for inspection, not for search.

### `DELETE /api/v1/knowledge-bases/{knowledge_base_id}/documents/{document_id}`

Member. `202` purge job. The document status becomes `deleting` and its chunks drop out of the published search filter as soon as the versioned points are removed or the document is excluded. Implementation choice, to be kept consistent: mark chunks excluded in the same transaction that sets `deleting`, and delete index points in the worker before removing rows. Queries filter `document.status = ready`, so exclusion is immediate once the transaction commits.

## 6. Query

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/query`

Viewer and above.

```json
{
  "query": "How does a cross-encoder rerank retrieved passages?",
  "mode": "hybrid",
  "generate": true,
  "overrides": {
    "dense_top_n": 80,
    "bm25_top_n": 80,
    "final_top_k": 5,
    "rrf_k": 60
  }
}
```

`mode`: `hybrid` (default), `vector`, or `bm25`.  
`generate`: default is the knowledge base’s `generation_enabled`.  
`overrides`: optional. Any value above the cap is `400`.

Non-streaming response `200`:

```json
{
  "request_id": "req_01j...",
  "knowledge_base_id": "uuid",
  "index_version": 3,
  "mode": "hybrid",
  "cache_hit": false,
  "retrieval": {
    "dense_candidates": 80,
    "bm25_candidates": 80,
    "fused_candidates": 126,
    "timings_ms": {
      "embed": 12,
      "vector": 18,
      "bm25": 15,
      "fusion": 1,
      "rerank": 240,
      "total": 310
    }
  },
  "citations": [
    {
      "rank": 1,
      "chunk_id": "uuid",
      "document_id": "uuid",
      "document_title": "Cross-encoder reranking",
      "heading_path": null,
      "page_start": 1,
      "page_end": 1,
      "score_type": "reranker",
      "score": 2.31,
      "text": "A cross-encoder jointly processes a query and a candidate passage..."
    }
  ],
  "answer": {
    "status": "completed",
    "text": "A cross-encoder scores each query-passage pair...",
    "model": "configured-model-name",
    "timings_ms": {"generation": 800}
  }
}
```

`answer.status`:

| Value | Meaning |
|---|---|
| `skipped` | `generate` was false. `text` is null |
| `completed` | Model returned text. Citations are the packed chunks, not parsed from the prose |
| `unavailable` | Provider missing, timed out, or errored before a stream started. Citations are still returned |
| `failed` | Used on the stream if tokens had already started |

`score_type` is `reranker` for hybrid and for any mode that reranks. Vector-only responses use `cosine`. BM25-only responses use `bm25`. Scores from different types must not be merged in the client into one sorted scale. The API already returns them in rank order.

Empty retrieval (no chunks) returns `200` with `citations: []` and, if generation was requested, `answer.status: skipped` and a message field `reason: no_evidence`. The model is not called on an empty pack.

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/query/stream`

Same body. Response `200` with `Content-Type: text/event-stream`.

```text
event: citations
data: {"citations": [ ... ], "retrieval": { ... }, "cache_hit": false}

event: token
data: {"text": "A cross-encoder "}

event: token
data: {"text": "scores each pair."}

event: done
data: {"answer_status": "completed", "model": "configured-model-name", "timings_ms": {"generation": 800, "total": 1100}}
```

On generation failure after citations:

```text
event: error
data: {"answer_status": "failed", "code": "dependency_unavailable", "request_id": "req_01j..."}
```

If retrieval itself fails, the connection returns a normal JSON error **before** the stream starts (HTTP 4xx/5xx), not an SSE error. Clients can treat HTTP status as retrieval success or failure.

Cache hits stream a single `citations` event (including the cached answer text as one `token` or as a `cached_answer` field on `citations`) and then `done`. Implementation should pick one and test it. **Decision:** cache hits send `citations` with `"cached_answer"` and then `done`, and do not pretend to tokenize. The client renders `cached_answer` immediately.

## 7. Analytics

### `GET /api/v1/knowledge-bases/{knowledge_base_id}/analytics`

Viewer. Query params: `from`, `to` (timestamps).

```json
{
  "from": "2026-12-01T00:00:00Z",
  "to": "2026-12-17T00:00:00Z",
  "queries": 1200,
  "cache_hit_ratio": 0.22,
  "errors": 15,
  "latency_ms": {
    "p50_total": 280,
    "p95_total": 900,
    "p95_rerank": 400,
    "p95_vector": 40,
    "p95_bm25": 35,
    "p95_generation": 1200
  },
  "median_fused_candidates": 140
}
```

This endpoint reads aggregated `retrieval_events`. It does not scan the corpus and it does not return query text.

### `GET /api/v1/knowledge-bases/{knowledge_base_id}/analytics/events`

Admin. Paginated recent events: timings, counts, `query_sha256`, error type, and raw query text only when it has not expired. Chunk text is not included.

## 8. Evaluation

Admin or a dedicated evaluator role. The first release lets `admin` and `owner` run evaluations. Members do not.

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/evaluation/datasets`

```json
{"name": "Support golden set"}
```

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/evaluation/datasets/{dataset_id}/cases`

```json
{
  "query": "How does BM25 help retrieve exact technical identifiers?",
  "relevance": {
    "chunk-uuid-1": 3,
    "chunk-uuid-2": 1
  }
}
```

Grades outside `0..3` are `400`. Chunk ids must belong to the same knowledge base and organization. This matches the reference file’s shape (`query`, `relevance` map) with chunk ids instead of teaching-passage ids.

### `POST /api/v1/knowledge-bases/{knowledge_base_id}/evaluation/datasets/{dataset_id}/runs`

```json
{
  "k": 5,
  "methods": ["bm25", "vector", "hybrid_rrf", "hybrid_reranked"],
  "overrides": {"dense_top_n": 100, "bm25_top_n": 100, "rrf_k": 60}
}
```

`202` with `run_id`. The run executes on a worker so it does not occupy an API worker for the whole set. It writes Recall@K, MRR, and nDCG@K per method using the ported metric functions.

### `GET /api/v1/knowledge-bases/{knowledge_base_id}/evaluation/runs/{run_id}`

```json
{
  "id": "uuid",
  "status": "completed",
  "k": 5,
  "index_version": 3,
  "case_count": 8,
  "metrics": [
    {"method": "bm25", "recall_at_k": 0.4, "mrr": 0.5, "ndcg_at_k": 0.45, "mean_latency_ms": 20},
    {"method": "vector", "recall_at_k": 0.5, "mrr": 0.55, "ndcg_at_k": 0.52, "mean_latency_ms": 30},
    {"method": "hybrid_rrf", "recall_at_k": 0.62, "mrr": 0.58, "ndcg_at_k": 0.57, "mean_latency_ms": 40},
    {"method": "hybrid_reranked", "recall_at_k": 0.62, "mrr": 0.7, "ndcg_at_k": 0.74, "mean_latency_ms": 280}
  ],
  "note": "Metrics describe this dataset and configuration only."
}
```

The `note` field is required in the payload so a UI cannot display the table as a universal leaderboard without also showing the dataset name and case count.

## 9. Benchmarks

Load tests are not an HTTP feature that “certifies” the product. A thin record exists so results have a home:

### `POST /api/v1/operations/benchmark-reports`

Operator credential or admin, disabled unless `BENCHMARK_REPORTS_ENABLED=true`.

```json
{
  "title": "100k chunks, hybrid, workstation",
  "chunk_count": 100000,
  "hardware_note": "8 vCPU, 32 GB, CPU inference",
  "settings": {"dense_top_n": 100, "bm25_top_n": 100, "final_top_k": 5},
  "locust": {"users": 20, "duration_s": 300, "p95_ms": 850, "rps": 12.4, "failure_ratio": 0.0}
}
```

The API stores the report. It does not run Locust inside the request. Locust remains a client in `loadtests/`. If this route feels early, the roadmap allows keeping reports as files until the table exists. The rule that matters: unpublished numbers do not appear in the UI.

## 10. Rate limits

Default proposals, configurable:

| Route class | Limit |
|---|---|
| Login | 10 / minute / IP |
| Query | 60 / minute / user |
| Upload complete | 30 / minute / user |
| Evaluation run | 5 / hour / knowledge base |

Exceeding a limit returns `429` with `Retry-After`.

## 11. Compatibility with the reference pipeline

A debug flag on the query endpoint is intentionally absent in production. Evaluators who want the four-way comparison use an evaluation run or a query mode plus the analytics timings.

Field mapping for people who know the reference code:

| Reference | API |
|---|---|
| `RetrievalConfig.dense_top_n` | knowledge base setting and `overrides.dense_top_n` |
| `bm25_top_n` | same pattern |
| `final_top_k` | same pattern; also the citation list length before context-budget trimming |
| `rrf_k` | same pattern |
| `search()["candidate_pool"]` | `retrieval.fused_candidates` count. The full pool is not returned on the hot path |
| `search()["hybrid_reranked"]` | `citations` when `mode=hybrid` |
| `search()["vector_only"]` | `mode=vector` |
| Sample `Document.id` | `chunk_id` after import |

Context-budget trimming can make the citation list shorter than `final_top_k`. The response should include both `final_top_k` requested and `packed_chunks` so that difference is visible. Add `packed_chunks` inside `retrieval` in the implementation even if an example above omitted it. **Required field:** `retrieval.packed_chunks`.

## 12. Frontend use of the API

The React application talks only to this HTTP API. It does not embed model credentials.

Screens implied by the contract:

- Sign in, register, organization switch
- Knowledge base list and settings
- Document upload (presign, PUT, complete) and status polling
- Query box with citations and a streaming answer
- Analytics summary
- Evaluation dataset and run result

Polling `GET document` every few seconds during ingestion is acceptable for the first UI. SSE for ingestion status can wait until polling is shown to be a problem.
