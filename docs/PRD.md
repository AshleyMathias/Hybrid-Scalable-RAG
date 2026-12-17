# Product Requirements Document

**Product:** Hybrid Scalable RAG Engine  
**Status:** Proposed for approval. No application code is in scope until this architecture is accepted.  
**Reference implementation:** [Hybrid-Retrieval-Reranking](https://github.com/AshleyMathias/Hybrid-Retrieval-Reranking) (MIT). That repository is a learning pipeline, not the product. Its retrieval stages, fusion math, reranking contract, and ranking metrics are the behavioral baseline.

## 1. Problem

Teams need grounded answers over large private document collections. A useful system has to:

- ingest documents that are too large to hold entirely in memory
- search **chunks**, because one source document can produce thousands of searchable units
- combine semantic and lexical retrieval, then rerank only a short candidate list
- serve concurrent users without mixing one tenant’s data with another’s
- show which passages supported an answer
- measure quality and latency before anyone calls the system scalable

The reference repository already demonstrates the retrieval idea on 20 in-memory passages. It does not operate a multi-user service, a durable index, or an answer-generation path.

## 2. Product goal

Deliver a production-oriented modular monolith that:

1. Authenticates users and isolates data by organization.
2. Accepts large documents into object storage and ingests them asynchronously.
3. Parses, chunks, embeds, and indexes those chunks for vector search and BM25.
4. Answers queries with hybrid retrieval, reciprocal rank fusion, cross-encoder reranking, and optional LLM generation with citations.
5. Records retrieval behavior and supports offline evaluation and load tests.

Success is measured by tests, labelled retrieval metrics, and published benchmarks. A design diagram is not evidence of throughput.

## 3. Users

| Actor | Need |
|---|---|
| Organization admin | Create knowledge bases, invite members, set retrieval defaults, delete or reindex collections |
| Member | Upload documents, ask questions, inspect citations |
| Viewer | Query knowledge bases they are allowed to read |
| Evaluator | Run labelled query sets and compare retrieval configurations |
| Operator | Watch ingestion lag, query latency, errors, and index health |

The first release supports human users in a browser and authenticated API clients. Public anonymous access is out of scope.

## 4. Scope

### 4.1 In scope for the product

1. Multi-user authentication and organization membership.
2. Knowledge base management, including per-base retrieval settings.
3. Large document upload via object storage, without loading the whole file into the API process.
4. Asynchronous ingestion: parse, chunk, embed, index.
5. Document parsing for a defined set of formats (see section 7).
6. Chunking with size, overlap, and structure hints from the parser.
7. Embedding generation with a configurable sentence-transformer model.
8. Vector indexing of chunks.
9. BM25 indexing of chunks.
10. Hybrid retrieval over one knowledge base.
11. Reciprocal rank fusion of the dense and sparse rankings.
12. Cross-encoder reranking of the fused candidate pool only.
13. Context construction under a token budget.
14. LLM answer generation through a provider interface.
15. Source citations that point at chunk and document metadata.
16. Streaming of the generated answer after retrieval finishes.
17. Query-result caching keyed by tenant, knowledge base, index version, and retrieval settings.
18. Retrieval analytics: stage latency, candidate-pool size, cache hit, errors.
19. Offline evaluation using Recall@K, MRR, and nDCG@K, preserving the reference metric definitions.
20. Operator monitoring: health, metrics, traces, and dashboards.
21. Load tests that report what was actually measured.

### 4.2 Explicitly out of scope until a later approved phase

- Splitting the monolith into independently deployed microservices.
- Multi-region active-active replication.
- Fine-tuning embedding or reranker models.
- Agentic tool use, web browsing, or multi-hop planners.
- OCR for scanned pages as a default parser. Scanned PDFs may be rejected with a clear error until an OCR stage is approved.
- Claiming a capacity number (documents, chunks, QPS) that has not been measured on stated hardware.

## 5. Reuse requirements

Do not re-derive the following. Port them, keep their contracts, and add parity tests against the reference behavior:

| Reference module | Contract to preserve |
|---|---|
| `RetrievalConfig` | Validated `dense_top_n`, `bm25_top_n`, `final_top_k`, `rrf_k`, embedding model name, reranker model name. Defaults: dense 100, BM25 100, final 5, `rrf_k` 60, `all-MiniLM-L6-v2`, `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| `fusion.reciprocal_rank_fusion` | Score is the sum of `1 / (rrf_k + rank)` using 1-based rank. Raw dense and BM25 scores are not added |
| `CrossEncoderReranker.rerank` | Scores query–passage pairs, sorts by that score, returns at most `top_k`. Empty candidate list returns empty |
| `evaluation.py` | `recall_at_k`, `reciprocal_rank`, `ndcg_at_k` with graded labels |
| Pipeline stages | Vector candidates and BM25 candidates are produced, fused, then reranked. Reranking never sees the full corpus |
| Score hygiene | Cosine, BM25, RRF, and cross-encoder scores stay labelled separately. The UI and API must not present them as one scale |

The reference in-memory `DenseRetriever` and `BM25Retriever` remain test oracles for small corpora. Production retrieval reads Qdrant and OpenSearch. The reference `search()` method embeds the query twice when it also returns a vector-only list. The service query path embeds the query once per request.

The Streamlit playground is a teaching UI. The product UI is a separate React application. The playground’s comparison of vector-only, hybrid, and hybrid-plus-rerank is a product feature for evaluators, not a reason to ship Streamlit.

## 6. Primary user journeys

### 6.1 Create a knowledge base and upload

1. An admin creates an organization and a knowledge base.
2. The base stores embedding model, vector dimension, reranker, chunk profile, and retrieval defaults.
3. A member uploads a file. The API streams bytes to object storage and records a document in `uploaded` state.
4. A worker parses the object in a streaming fashion, writes chunks in batches, embeds those batches, and upserts vector and BM25 indexes.
5. The document becomes `ready` only after the chunk rows and both indexes agree on the same index version.
6. Failure leaves the document `failed` with the stage and error. Successful chunks from a failed document are not visible to queries.

**Exit:** document status is `ready`, chunk count is persisted, and a sample query can retrieve a chunk from that document.  
**Failure:** status is `failed` or remains in a non-ready state past the job timeout. The user can see the stage and retry.

### 6.2 Ask a question

1. A member submits a query to one knowledge base.
2. The service checks membership, loads the base’s retrieval settings, and applies any request overrides inside server caps.
3. If a cache entry matches the tenant, base, index version, normalized query, and settings, the service returns it and records a cache hit.
4. Otherwise it embeds the query once, runs vector search and BM25 search with mandatory tenant and knowledge-base filters, fuses with RRF, and reranks the fused pool.
5. It builds a context pack from the top passages within a token budget, dropping duplicate or heavily overlapping chunks.
6. If generation is requested, the LLM answers from that context only and the response lists citations. If generation is off, the response is the ranked passages.
7. Optional streaming sends citation metadata first, then answer tokens. Retrieval itself is not token-streamed.

**Exit:** HTTP 200 or a completed SSE stream containing passages and, when requested, an answer whose citations refer to returned chunks.  
**Failure:** a structured error. The service does not invent citations for chunks it did not retrieve.

### 6.3 Compare retrieval settings

An evaluator runs a labelled set through BM25, vector, hybrid RRF, and hybrid plus reranking, using the same judgments. The report shows Recall@K, MRR, and nDCG@K per method, plus stage latencies. Results are scoped to that dataset and are not advertised as a universal ranking of methods.

### 6.4 Operate

Operators see request rate, stage latency, ingestion lag, queue depth, cache hit ratio, and error rate. They can tell a slow reranker from a slow vector search. Dashboards do not include document body text.

## 7. Functional requirements

### 7.1 Identity and tenancy

- Email and password authentication to start. Sessions or JWTs are issued by the API. Passwords are hashed with a modern password hash (Argon2id).
- A user may belong to multiple organizations. Every request acts in exactly one organization, taken from the membership on the token, not from an unchecked client-supplied tenant id.
- Roles: `owner`, `admin`, `member`, `viewer`.
- Viewers can query. Members can upload. Admins manage bases, members, and reindex jobs. Owners can delete an organization.
- Knowledge bases belong to one organization. Cross-organization listing is impossible through the API.

### 7.2 Knowledge bases

- Create, read, update, archive.
- Settings: display name, description, embedding model, embedding dimension, reranker model, chunk size, chunk overlap, `dense_top_n`, `bm25_top_n`, `final_top_k`, `rrf_k`, context token budget, generation enabled by default or not.
- Changing embedding model or chunk profile creates a new index version and a reindex job. Queries keep using the previous ready version until the new version is published.
- Server-side caps reject dangerous overrides. Initial caps, which are operating limits rather than tuned optima: `dense_top_n` ≤ 250, `bm25_top_n` ≤ 250, fused pool presented to the reranker ≤ 500, `final_top_k` ≤ 20, context budget ≤ 8,000 tokens. Caps live in configuration.

### 7.3 Documents and ingestion

- Supported first formats: `.txt`, `.md`, `.html`, `.pdf` with a text layer, `.docx`.
- Maximum object size is configurable. Default proposal: 100 MB per object. Larger files are rejected before ingestion starts.
- Upload path: client sends the file to object storage (presigned PUT) or streams through the API to object storage. The API process does not `read()` an entire large file into a single bytes object.
- Parsing is streaming or page-at-a-time. Extracted text is emitted in windows.
- Chunk identity is stable for a document checksum, chunk profile, and chunk index, so retries upsert instead of duplicating.
- Document states: `pending_upload`, `uploaded`, `parsing`, `chunking`, `embedding`, `indexing`, `ready`, `failed`, `deleting`.
- Delete removes the object, chunk rows, vector points, and BM25 documents for that file. Queries stop seeing the file once delete is accepted; a background job finishes storage cleanup. A failed cleanup stays visible to operators.

### 7.4 Indexing model

The searchable unit is a **chunk**.

A chunk record carries organization id, knowledge base id, document id, chunk index, text, token count, heading path when the parser has one, page range when the format has pages, and the index version.

Qdrant stores the embedding and the same identifiers as payload filters. OpenSearch stores the chunk text for BM25 and the same identifiers as term filters. PostgreSQL is the system of record for chunk text and metadata. Indexes can be rebuilt from PostgreSQL.

One million source documents is not one million vectors. Capacity planning uses chunk counts. A 100 MB corpus of long PDFs can produce orders of magnitude more chunks than files.

### 7.5 Query, context, and generation

- Required filter on every search: organization id, knowledge base id, and the published index version.
- Hybrid mode is the default. Vector-only and BM25-only exist for evaluation and debugging.
- Reranking runs on the fused unique chunks. It does not run on the corpus.
- Context packing orders reranked chunks, skips near-duplicates, and stops at the token budget. Each packed chunk keeps document title, document id, chunk id, and location.
- The generation prompt instructs the model to answer from the supplied passages and to cite chunk ids. The API still attaches the retrieved citations itself so citation presence does not depend on the model echoing them.
- If the LLM times out or is unconfigured, the API returns the passages with `answer_status: unavailable` and does not fabricate an answer.
- Streaming uses server-sent events: `citations`, zero or more `token` events, then `done` or `error`.

### 7.6 Cache

- Cache key includes organization id, knowledge base id, published index version, normalized query text, retrieval settings, generation flag, and model id.
- Entries are stored in Redis with a TTL.
- Publishing a new index version changes the key, so stale answers are not served.
- Cache values are never shared across organizations.
- Cache stores the response payload, not a license to skip authorization. Authorization still runs before a cache read.

### 7.7 Analytics, evaluation, benchmarking

- Each query writes a retrieval event: timings for embed, vector search, BM25, fusion, rerank, context packing, generation, and total; candidate counts; cache hit; error class. Query text retention is configurable and defaults to hashed text plus a short-lived encrypted or access-controlled raw field for debugging.
- Evaluation datasets store queries and graded relevance (`0..3`) against chunk ids, matching the reference judgement style.
- A run compares methods on Recall@K, MRR, and nDCG@K and stores the configuration used.
- Locust scenarios cover upload-complete plus query concurrency. Results are recorded with hardware, dataset chunk count, and settings. The product copy uses those reports and does not invent QPS figures.

### 7.8 Monitoring

- Liveness and readiness endpoints.
- Prometheus metrics and Grafana dashboards for API, workers, datastore health, and stage latency.
- OpenTelemetry traces with a request id that crosses API and worker logs.
- Structured logs. Document and chunk text are not logged at info level.

## 8. Non-functional requirements

| Area | Requirement |
|---|---|
| Isolation | A bug in a single query must still have a second barrier: PostgreSQL row-level security and mandatory search filters |
| Secrets | Model and datastore credentials come from the environment or a secret store. Nothing secret is committed |
| Ingestion / query split | Query processes do not parse or embed whole documents inline. Ingestion workers own that work |
| Backpressure | Upload and enqueue fail with a clear error when the job queue is past its configured depth |
| Idempotency | Ingestion tasks and index upserts are safe to retry |
| Timeouts | Each external call (Qdrant, OpenSearch, Redis, object storage, LLM) has a timeout |
| Retries | Transient datastore and object-storage errors retry with bounded exponential backoff. Validation errors do not retry |
| Observability | A failed query can be tied to a request id and a failed stage without reading document contents in the log |
| Tests | Unit tests for fusion, metrics, config caps, authz, and chunking. Integration tests against Compose dependencies. Load tests are a separate, reported activity |
| Accessibility | The web UI is keyboard reachable and does not rely on color alone for status |

Latency and throughput targets are **hypotheses** until a benchmark on a named dataset and machine says otherwise. Proposed initial hypotheses to test, not commitments:

- Interactive query overhead excluding LLM generation stays understandable on a developer workstation for a knowledge base of at least 100,000 chunks.
- Ingestion keeps a bounded memory footprint while parsing a file at the configured maximum size.

## 9. Configuration the operator can change without a code edit

- Database, Qdrant, OpenSearch, Redis, and object-storage endpoints.
- LLM provider, model name, and API base URL.
- Embedding and reranker model names and device (`cpu` or `cuda`).
- Retrieval caps and default retrieval parameters.
- Chunk defaults, max upload bytes, allowed content types.
- Cache TTL, queue concurrency, retry counts.
- Log level and whether raw query text is retained.

## 10. Acceptance for the architecture phase

This phase is accepted when reviewers agree with:

- the modular-monolith boundaries in `SYSTEM_ARCHITECTURE.md`
- chunk-level indexing and PostgreSQL as the chunk system of record in `DATABASE_DESIGN.md`
- the API shape in `API_SPECIFICATION.md`
- the phased delivery order in `DEVELOPMENT_ROADMAP.md`
- the decision to port reference algorithms and replace only the in-memory indexes

Implementation does not start from this PRD alone. It starts from an explicit approval of the five documents together.

## 11. Assumptions

- The isolation boundary customers care about first is the organization.
- English text is the first retrieval target. Analyzers and embedding models can change per knowledge base later.
- One embedding model is active per published index version.
- Operators will run Docker Compose for local and single-host deployments.
- The reference repository’s MIT license allows porting its small retrieval modules with the copyright notice retained.
- An OpenAI-compatible HTTP API is the first LLM adapter. Other providers implement the same interface.
- Human review remains required before destructive actions: organization delete, knowledge-base purge, and embedding-model change.
