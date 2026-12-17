# System Architecture

**Product:** Hybrid Scalable RAG Engine  
**Style:** Modular monolith, with boundaries that can later become separate processes.  
**Status:** Proposed for approval.

This document records engineering decisions. It does not claim measured throughput.

## 1. What already exists

The reference repository (`Hybrid-Retrieval-Reranking`) is an in-process teaching pipeline:

```text
query
  ├─ DenseRetriever   (sentence-transformers, NumPy cosine, all vectors in memory)
  └─ BM25Retriever    (rank-bm25 BM25Okapi, full score array in memory)
        └─ reciprocal_rank_fusion
              └─ CrossEncoderReranker on the fused list only
                    └─ Top-K passages
```

There is no LLM call, no user, no durable index, and no chunker. `examples/evaluate_pipeline.py` compares BM25, vector, hybrid, and reranked output with Recall@K, MRR, and nDCG@K. A Streamlit app exposes the same comparison on 20 sample passages.

The production system keeps that stage order and those pure functions. It replaces the two in-memory indexes, wraps the pipeline in a multi-tenant service, and adds ingestion, generation, cache, and operations.

## 2. Architectural drivers

| Driver | Decision |
|---|---|
| Correctness of hybrid search is already specified | Port fusion, metrics, config validation, and the rerank contract. Parity-test them |
| Documents explode into chunks | Index chunks. Track chunk counts, not file counts, as the search cardinality |
| Large files | Stream bytes to object storage. Parse in windows. Batch inserts and embedding calls |
| Reranking cost | Candidate retrieval, then rerank the fused unique set, capped |
| Independent scaling later | Ingestion is already a queue. Query code never imports worker implementation details except through interfaces |
| Tenant safety | Organization id is derived from authentication. Every store filters on it. PostgreSQL row-level security is a second barrier |
| Honest performance | Benchmarks are a product output. Documentation speaks only about runs that have been executed |

## 3. System context

```text
Browser (React)
    │  HTTPS
    ▼
FastAPI modular monolith
    │
    ├─ PostgreSQL     system of record (users, documents, chunk text, jobs, analytics)
    ├─ MinIO          original file bytes
    ├─ Redis          cache, rate limit, Celery broker and results
    ├─ Qdrant         chunk vectors
    ├─ OpenSearch     chunk BM25
    └─ LLM provider   answer generation only (optional)

Celery workers (same codebase, different process)
    └─ parse → chunk → embed → upsert Qdrant → upsert OpenSearch → publish

Prometheus scrapes API and worker metrics
Grafana reads Prometheus
OpenTelemetry exports traces
```

One deployable application image serves HTTP. A second process, from the same image, runs Celery. That split is the ingestion/query boundary. It is not a microservice mesh. Both processes share the database and the queue.

Adding more API replicas or more worker replicas is allowed later because neither process stores the corpus in local memory as the source of truth. Embedding and reranker models may be loaded inside the process that needs them. That is a placement choice with a measured memory cost, not a reason to split services on day one.

## 4. Bounded modules

Each module owns its tables and exposes an application service. Other modules depend on interfaces, not on concrete clients.

| Module | Responsibility | Must not |
|---|---|---|
| `identity` | Users, sessions, organizations, memberships, roles | Read chunk text |
| `knowledge` | Knowledge base lifecycle and retrieval settings | Call the LLM |
| `documents` | Upload sessions, document metadata, delete/reindex requests | Embed inline in the request |
| `ingestion` | Parse, chunk, embed, index, state machine | Serve user queries |
| `retrieval` | Embed query, vector search, BM25, RRF, rerank | Parse files |
| `generation` | Context packing, prompt, provider call, stream, citations | Choose an index |
| `evaluation` | Datasets, labels, offline runs, metric report | Mutate production indexes |
| `analytics` | Retrieval events and aggregate read models | Change ranking |
| `platform` | Config, logging, errors, DB session, telemetry, health | Business rules |

Dependency direction is inward: API adapters → application services → domain types → ports. Infrastructure adapters implement ports.

### 4.1 Dependency injection

Composition lives in one place (`app/bootstrap.py`). Services receive ports in their constructors:

- `VectorIndex`, `LexicalIndex`, `ChunkStore`, `ObjectStore`, `Embedder`, `Reranker`, `LanguageModel`, `Cache`, `Clock`, `UnitOfWork`

Tests pass fakes. The reference in-memory dense and BM25 implementations can sit behind `VectorIndex` and `LexicalIndex` for algorithm tests. Production wires Qdrant and OpenSearch.

Configuration is a validated Pydantic settings object loaded from the environment. Defaults match `RetrievalConfig` where the reference project defined them.

### 4.2 Async I/O

FastAPI handlers that wait on PostgreSQL, Redis, Qdrant, OpenSearch, MinIO, or the LLM use non-blocking clients.

Sentence-transformer and cross-encoder inference is CPU or GPU work. Those calls run through a bounded executor or a dedicated inference function that does not block the event loop with a naked synchronous call inside an `async def`. Embedding batches for ingestion run in the worker process, where blocking the worker slot is acceptable and concurrency is the Celery prefetch setting.

Celery tasks are synchronous worker functions. They are not FastAPI background tasks. A request only enqueues work and returns.

## 5. Query path

```text
authorize
  → load knowledge base and published index version
  → clamp retrieval overrides to caps
  → cache lookup (after auth)
  → embed query once
  → parallel:
        vector search(top dense_top_n, filters)
        BM25 search(top bm25_top_n, filters)
  → RRF
  → truncate fused list to rerank cap
  → cross-encoder rerank to final_top_k
  → pack context to token budget
  → if generate: LLM, then attach server-side citations
  → store retrieval event
  → cache write
  → JSON or SSE
```

Vector and BM25 search run concurrently and both must finish or the request fails, unless degraded mode is explicitly enabled for that environment. Degraded mode, if switched on, returns a response field `retrieval_mode: partial` and names which leg was skipped. The default is fail-closed. A silent BM25-only answer during a Qdrant outage would look like a successful hybrid result.

RRF uses rank only:

```text
score(chunk) = Σ 1 / (rrf_k + rank)
```

`rank` is 1-based in each list. A chunk that appears in both lists is one candidate. This is the reference implementation’s rule.

The reranker receives `(query, chunk_text)` pairs from the fused pool. Its score is stored as `reranker_score`. API responses include `score_type` so clients cannot treat cosine, BM25, RRF, and reranker numbers as comparable.

### 5.1 Context construction

Input is the reranked list.

1. Walk in rerank order.
2. Drop a chunk whose normalized text overlap with an already packed chunk exceeds a configured threshold.
3. Stop when the next chunk would exceed the token budget.
4. Emit citations in that packed order.

The packer uses a real tokenizer for the configured embedding or a documented approximation (for example, a word-piece count). The method is recorded on the response as `token_counter`.

Generation prompts include only packed chunk text plus ids. The model is not given tools in this product phase.

### 5.2 Streaming

Retrieval and reranking complete before the first answer token. The SSE stream then sends:

1. `citations` — the packed sources
2. `token` — answer deltas
3. `done` — usage and timings, or `error` if generation fails after citations were sent

Clients can render sources while the answer is still streaming. If generation fails mid-stream, citations already sent remain valid retrieval results and `answer_status` becomes `failed`.

## 6. Ingestion path

```text
presigned upload or streamed upload
  → object in MinIO
  → document row: uploaded
  → Celery: parse
        stream pages or bytes
        emit text windows
  → Celery: chunk
        write chunk rows in batches (text in PostgreSQL)
  → Celery: embed
        batch encode, never the whole document as one string
  → Celery: index
        upsert Qdrant points
        upsert OpenSearch documents
  → compare counts
  → publish index version for that document
  → document row: ready
```

Workers checkpoint the last completed stage on the document and job row. A retry resumes at the failed stage. Returning to `chunking` deletes that document's chunk rows in the same transaction, so the replay can write the same chunk indexes again. Embedding and indexing retries keep the rows. Upserts use chunk id as the point id and document id in both indexes, so a replay does not create duplicates.

The document change and one `outbox_events` row commit together. `published_at` stays null until a dispatcher publishes it. The request path does not enqueue Celery before that commit. See the database design for the outbox columns.

A document is queryable only when its chunks are on the knowledge base’s published index version and both index flags are set. Partial worker success stays invisible to search.

Chunking strategy for the first release:

- Target size and overlap are token counts on the knowledge base (starting point: 400 tokens, 80 overlap). These are defaults to benchmark, not claimed optima.
- When the parser emits headings or pages, those boundaries are preferred split points and are stored on the chunk.
- The reader never materializes the whole extracted document as one string when the extractor can iterate pages or sections.

Parent-child chunks (small child for search, larger parent for context) are a later experiment. The schema leaves room for `parent_chunk_id` without requiring it in the first index format. See the roadmap.

## 7. Storage roles

| Store | Role | Not used for |
|---|---|---|
| PostgreSQL | Transactional system of record, including chunk text | ANN search, BM25 |
| Qdrant | Approximate nearest neighbor over chunk embeddings, with payload filters | Full document bytes, user accounts |
| OpenSearch | BM25 over chunk text, with term filters | Vectors, authentication |
| Redis | Cache, rate limits, Celery broker | System of record |
| MinIO | Original bytes and, if needed, parser artifacts | Search |

PostgreSQL holds chunk text so reranking, citations, and index rebuilds do not depend on re-parsing files. Vectors are not copied into PostgreSQL. If chunk text volume becomes a problem, a later phase can move bodies to object storage after a measurement shows it is necessary. That move is not part of the first design.

Rebuild rule: given chunk rows for an index version, workers can recreate Qdrant and OpenSearch from PostgreSQL without reading MinIO again, as long as the embedding model matches the version.

## 8. Multi-tenant isolation

1. The session contains `user_id` and `organization_id`.
2. Application queries always include `organization_id` from that session.
3. PostgreSQL row-level security policies require `organization_id = current_setting('app.organization_id')` for tenant tables. The API sets that setting on each transaction.
4. Qdrant and OpenSearch queries always include a filter on `organization_id`, `knowledge_base_id`, and `index_version`. There is no unfiltered search method on the production adapters.
5. Redis keys are prefixed with organization id and knowledge base id.
6. Object keys are `org/{organization_id}/kb/{knowledge_base_id}/doc/{document_id}`.
7. Presigned URLs are short-lived and scoped to that key.
8. Logs may contain ids. They must not contain chunk text.

Shared indexes with mandatory filters are the first deployment shape. A collection or index per organization is a later option if a threat model requires physical separation. The payload fields that make that move possible are required from the first write.

## 9. Retrieval parameters

Stored on the knowledge base, overridable per request inside caps:

| Parameter | Reference default | Role |
|---|---|---|
| `dense_top_n` | 100 | Vector candidate depth |
| `bm25_top_n` | 100 | Lexical candidate depth |
| `rrf_k` | 60 | RRF smoothing constant |
| `final_top_k` | 5 | Passages kept after rerank |
| embedding model | `sentence-transformers/all-MiniLM-L6-v2` | Also fixes vector dimension for that index version |
| reranker model | `cross-encoder/ms-marco-MiniLM-L-6-v2` | Applied only to the fused pool |

Caps and the rerank-pool ceiling live in service configuration so an operator can tighten them without a schema change. Request values above a cap are rejected with a validation error. They are not silently clamped, because silent clamping hides the experiment the caller thought they ran. Knowledge-base defaults are validated against the same caps when saved.

Changing the embedding model does not rewrite vectors in place. It starts a new index version. Queries stay on the published version until an admin publishes the rebuild.

## 10. LLM providers

`LanguageModel` has:

- `complete(prompt, timeout) -> text`
- `stream(prompt, timeout) -> token iterator`

The first adapter is an OpenAI-compatible chat API, configured with base URL, model name, and API key from the environment. A fake adapter returns a deterministic string for tests. Adding a provider means a new adapter, not a change to retrieval.

The provider never receives a search filter and cannot widen the corpus. It sees the packed context only.

## 11. Reliability

### 11.1 Trust and verification

| Assumption | How it is checked |
|---|---|
| RRF matches the reference math | Parity tests on fixed ranked lists |
| Rerank only sees candidates | Test that the reranker port is called with the fused ids and no others |
| Tenant filter is always present | Adapter tests fail if a search request omits `organization_id` |
| A ready document is actually indexed | Ingestion completion checks chunk count against both indexes |
| Citations refer to retrieved chunks | Generation tests reject unknown chunk ids in the server-built citation list |
| Metrics match the reference | Same inputs as `evaluation.py` unit tests |

An ingestion job that finished without that count check is not successful. A query that returned text without citations, when citations were required, is not successful.

### 11.2 Failure handling

| Failure | Retry | Fallback | Escalation |
|---|---|---|---|
| Transient network error to Qdrant, OpenSearch, MinIO, PostgreSQL | Bounded exponential backoff | None on the query path by default | Error response with `request_id` and stage; metric increment |
| Poison document (unsupported format, encrypted PDF) | No | Document `failed` with reason | Visible in the document API; operator log |
| Worker crash mid-embed | Celery retry from last stage; upserts are idempotent | Document stays non-ready | Job attempt count exceeds limit → `failed` |
| LLM timeout | One retry inside the provider timeout budget | Return passages with `answer_status: unavailable` | Metric and trace |
| Redis cache outage | No retry loop on the hot path beyond a short timeout | Bypass cache and answer from indexes | Readiness can stay green if indexes are healthy; cache health is a separate signal |
| Queue depth over cap | No | Reject new enqueue with 429 or 503 | Alert on queue depth |

Irreversible actions require an explicit admin request and a confirmation flag: delete organization, purge knowledge base, publish an index version that drops the previous one. Workers will not delete the previous index version until the new version is published and a retention window has passed.

### 11.3 Human oversight

- Membership changes and destructive deletes are authenticated admin actions, not worker decisions.
- Evaluation labels are data, not an automatic judgement the system treats as ground truth beyond that dataset.
- Model swaps that reindex a base are started by an admin.

## 12. Observability

Structured log fields: `timestamp`, `level`, `message`, `request_id`, `organization_id`, `knowledge_base_id`, `user_id`, `stage`, `duration_ms`, `error_type`.

Traces: one span per stage named above, parented to the HTTP or Celery span.

Metrics (names illustrative):

- `http_requests_total`, `http_request_duration_seconds`
- `retrieval_stage_duration_seconds{stage}`
- `retrieval_candidates{leg}`
- `retrieval_cache_hits_total`
- `ingestion_documents{status}`
- `ingestion_stage_duration_seconds{stage}`
- `celery_queue_depth`
- `llm_request_duration_seconds`, `llm_errors_total`

Dashboards:

- Query latency broken into stages
- Ingestion lag (uploaded time → ready time)
- Error rate by stage
- Index freshness (unpublished chunk count)

## 13. Security

- TLS terminates at the edge. Compose for local development may use HTTP and must not be described as a production network.
- Passwords hashed with Argon2id. Session tokens are random and stored hashed, or JWTs are signed with a rotating secret from the environment.
- Authorization checks sit in application services, with database policies underneath.
- Upload content type and extension are both checked. Size is enforced by the presigned policy and again by the object’s recorded length.
- HTML from source documents is treated as data. The UI renders extracted text, not raw HTML from the corpus.
- Dependencies are pinned in a lock file when implementation starts. This architecture document does not vendor them yet.
- No API key, MinIO secret, or database password appears in images, docs, or default config files. `.env.example` will list variable names only.

## 14. Process model and future split

Stay one codebase until a measured bottleneck says a boundary should move.

| Future split candidate | Split only when |
|---|---|
| Ingestion workers | Already a separate process. Further split by stage only if embed throughput starves parsing in a benchmark |
| Inference (embed + rerank) | GPU hosts should not also be the general API fleet, and a benchmark shows contention |
| Query API replicas | CPU on the API, not index latency, is the limiter |
| Dedicated index services | Qdrant and OpenSearch are already separate products. Do not wrap them in extra custom services without a reason |

Internal module boundaries are the migration path. Extracting a service later means moving one module and its adapter behind the port that already exists.

## 15. Recommended repository layout

The new project lives beside the reference repository. It does not overwrite that repository.

```text
.
├── docs/
│   ├── PRD.md
│   ├── SYSTEM_ARCHITECTURE.md
│   ├── DATABASE_DESIGN.md
│   ├── API_SPECIFICATION.md
│   └── DEVELOPMENT_ROADMAP.md
├── backend/
│   ├── pyproject.toml
│   ├── alembic/
│   ├── app/
│   │   ├── main.py
│   │   ├── bootstrap.py
│   │   ├── api/                  # FastAPI routers, schemas, SSE
│   │   ├── platform/             # settings, logging, errors, db, telemetry
│   │   ├── modules/
│   │   │   ├── identity/
│   │   │   ├── knowledge/
│   │   │   ├── documents/
│   │   │   ├── ingestion/
│   │   │   ├── retrieval/        # ports + RRF + pipeline orchestration
│   │   │   ├── generation/
│   │   │   ├── evaluation/
│   │   │   └── analytics/
│   │   └── workers/
│   │       ├── celery_app.py
│   │       └── tasks.py
│   └── tests/
│       ├── unit/
│       ├── integration/
│       └── parity/               # fixed cases from the reference project
├── frontend/
│   ├── package.json
│   ├── vite.config.ts
│   ├── tailwind.config.ts
│   └── src/
│       ├── app/
│       ├── pages/
│       ├── components/
│       └── api/
├── infra/
│   ├── docker-compose.yml
│   ├── Dockerfile.backend
│   ├── prometheus/
│   ├── grafana/
│   └── otel/
├── loadtests/
│   └── locustfile.py
└── reference/                    # optional submodule or pinned copy notice
    └── NOTICE.md                 # MIT attribution for ported modules
```

`retrieval` contains the ported pure functions (`rrf`, metric functions, config rules) and the orchestration that calls ports. Qdrant and OpenSearch clients live in infrastructure adapters inside that module or in `platform` adapters imported only by bootstrap. Application services do not import those clients directly.

## 16. Technology mapping

| Concern | Choice | Why this, given the constraints |
|---|---|---|
| HTTP API | FastAPI, Pydantic | Async I/O, typed schemas, SSE support |
| ORM and migrations | SQLAlchemy, Alembic | Explicit schema evolution; row-level security stays in SQL migrations |
| Queue | Celery + Redis | Separate ingestion process without introducing another application platform |
| Vectors | Qdrant | Payload filters for tenant, base, and index version |
| Lexical | OpenSearch | BM25 at chunk scale; the in-memory `get_scores` full scan does not survive large corpora |
| Cache and broker | Redis | Same product, different logical DB indexes or key prefixes for cache vs broker |
| Objects | MinIO | S3-compatible local and single-host storage |
| Embeddings | sentence-transformers | Matches the reference stack |
| Rerank | sentence-transformers `CrossEncoder` | Matches the reference stack |
| UI | React, TypeScript, Vite, Tailwind | Product UI. Streamlit stays in the reference repo |
| Tests | pytest; Locust for load | Unit and integration first; load results reported separately |
| Metrics and traces | Prometheus, Grafana, OpenTelemetry | Stage-level latency is the only way rerank cost stays visible |

## 17. Decisions log

| ID | Decision | Consequence |
|---|---|---|
| D1 | Modular monolith | One repo, two process roles (API, worker). No custom microservice network |
| D2 | Chunk is the search document | Schema, indexes, and metrics use chunks. File counts are inventory, not search cardinality |
| D3 | PostgreSQL owns chunk text | Rebuild indexes without re-parsing. Postgres storage grows with chunks |
| D4 | Port RRF and metrics; replace indexes | Behavioral continuity with the reference project. New failure modes are in I/O, not in fusion math |
| D5 | Fail-closed hybrid search | An index outage is an error unless a named degraded mode is configured |
| D6 | Reject over-cap retrieval overrides | Callers see the configuration they will actually run |
| D7 | Server-built citations | Answer text may quote sources, but the citation list is the retrieved pack |
| D8 | Shared indexes, mandatory filters, plus RLS | Faster first deployment. Physical index-per-tenant remains possible because every point is tagged |
| D9 | Cache key includes index version | Publishing a rebuild invalidates answers without a scan |
| D10 | No scalability claim without a recorded benchmark | Roadmap includes Locust and a written report before any capacity language in the UI |

## 18. Risks

| Risk | Why it matters | Mitigation in this design |
|---|---|---|
| Chunk explosion | A “small” file set becomes a large ANN and BM25 corpus | Chunk metrics, batched indexing, search limits, benchmarks on chunk count |
| Rerank latency | Cross-encoders dominate interactive latency | Cap the fused pool; measure the rerank stage separately; keep `final_top_k` small |
| Filter omission | A missing tenant filter leaks data | No unfiltered method; tests; RLS |
| Dual-index drift | Qdrant and OpenSearch disagree | Chunk flags, count check, queries use published version only |
| Embedding model swap | Dimension and geometry change | New index version, explicit publish |
| Memory in workers | A parser that reads a whole PDF still violates the constraint | Streaming/page iteration is an acceptance test, not a hope |
| Cache poisoning across tenants | Wrong key design leaks answers | Organization id in the key; auth before read |
| Copying the demo’s full-scan BM25 | Would reintroduce the scaling wall | Production lexical port is OpenSearch only; in-memory BM25 is a test double |
| Premature services | Operational cost before a bottleneck exists | D1 |
| Metric theater | A 20-document teaching set is not a benchmark | Evaluation reports name the dataset. The reference set may be imported as a smoke corpus only |

## 19. What implementation must not do

State these as build rules:

- Keep ingestion and query processing independent.
- Stream large documents and batch their chunks.
- Retrieve candidates, then rerank that set.
- Read secrets from the environment.
- Put organization scope on every persisted chunk and every search.
- Treat benchmark reports as the only source of capacity statements.
- Leave the reference repository intact. Port code in; do not rewrite that repo in place.
