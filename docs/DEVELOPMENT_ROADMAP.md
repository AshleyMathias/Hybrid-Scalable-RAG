# Development Roadmap

**Product:** Hybrid Scalable RAG Engine  
**Status:** Proposed for approval.  
**Rule:** Do not start a phase until the previous phase’s exit checks pass. Do not start Phase 1 until these five documents are approved.

The reference repository stays untouched. Work happens in this project. Ported files keep the MIT copyright notice in `reference/NOTICE.md` or the file header.

## 1. Goal and success criteria

**Goal:** A single-organization-capable modular monolith that ingests documents into chunks, answers from hybrid retrieval plus reranking, cites sources, and can be measured.

**The product is successful for a phase only when the exit checks for that phase have been run and recorded.** A running process, a green import, or a screenshot is not enough.

Overall success, after Phase 6, means all of the following exist as evidence:

- Automated tests cover RRF parity, metric parity, authorization, tenant filters, chunking memory behavior on a large fixture, and the query stage order.
- A labelled evaluation report names the dataset, the chunk count, and the four methods (BM25, vector, hybrid RRF, hybrid plus rerank).
- A load-test note names hardware, chunk count, concurrency, and p95 latency by stage.
- No document, issue, or UI string states a capacity figure that those notes do not contain.

## 2. Phase summary

| Phase | Outcome | Process split |
|---|---|---|
| 0 | Architecture approval (this pack) | None |
| 1 | Empty service boots with Compose, auth, and RLS | API only |
| 2 | Ported retrieval core and parity tests | Still in-process fakes |
| 3 | Upload, parse, chunk, durable chunk text | API + worker |
| 4 | Qdrant and OpenSearch indexes, hybrid query, no LLM | API + worker |
| 5 | Context, citations, streaming generation, cache | API + worker |
| 6 | Analytics, evaluation runs, dashboards, Locust report | API + worker + obs stack |
| Later | Parent-child chunks, OCR, index-per-tenant, inference split | Only with a new approval |

Phases 1–6 are the first product. They are still one codebase.

## 3. Phase 0 — Approve the architecture

**Objective:** Reviewers accept the module boundaries, chunk-level indexing, store roles, API shape, and the decision to port the reference algorithms.

**Exit:** Explicit approval of `PRD.md`, `SYSTEM_ARCHITECTURE.md`, `DATABASE_DESIGN.md`, `API_SPECIFICATION.md`, and this roadmap.

**Failure:** Disagreement on tenancy, on PostgreSQL as the chunk system of record, or on fail-closed hybrid search. Resolve in the docs before coding.

**Human gate:** Approval is the gate. Implementation is the irreversible spend of engineering time.

## 4. Phase 1 — Platform skeleton

**Objective:** A deployable API shell with identity and an empty knowledge-base module.

**Build:**

- Repository layout from the architecture doc
- Docker Compose: PostgreSQL, Redis, MinIO, Qdrant, OpenSearch, API. Workers can be present and idle
- FastAPI, Pydantic settings from the environment, structured logging, request ids
- Alembic migration for users, organizations, memberships, sessions, knowledge bases
- RLS policies and composite foreign keys for those tables
- Register, login, logout, switch organization, create and list knowledge bases
- `/health`, `/ready`, `/metrics`
- React shell: sign in, create a knowledge base, see an empty document list
- `.env.example` with names and no secrets

**Exit checks:**

- Compose comes up from a documented command
- A user in organization A cannot read organization B’s knowledge base (API test and a direct SQL test with the app role)
- Ready endpoint fails when Postgres is stopped
- Frontend sign-in and knowledge-base creation work in a browser against the local API

**Failure:** Any cross-tenant read, or secrets committed in Compose defaults that are real credentials rather than local-only development values. Local Compose passwords must be obviously local and documented as such.

## 5. Phase 2 — Port the retrieval core

**Objective:** The math and stage order match the reference project before any network index exists.

**Build:**

- Port `reciprocal_rank_fusion`, metric functions, and config validation
- Define ports: `VectorIndex`, `LexicalIndex`, `Embedder`, `Reranker`
- In-memory adapters used only in tests, including the reference dense and BM25 behavior behind fakes
- Orchestrator: one query embedding, parallel candidate fetch, RRF, rerank cap, top-k
- Parity tests using fixed ranked lists from the reference tests (RRF reward for documents in both lists; nDCG perfect order; reranker sort)
- Unit tests that the reranker is invoked with the fused ids only

**Exit checks:**

- `pytest` parity suite passes without downloading model weights (same discipline as the reference CI)
- A separate optional test, not required in default CI, can load the real MiniLM models
- Reviewer can see that production adapters are not imported by the orchestrator module

**Failure:** Re-implementing RRF with score mixing, or calling the reranker with a corpus-sized list in a test fixture that claims to be the query path.

**Do not:** Build FastAPI query routes yet, beyond a temporary internal test harness if needed. The public query API arrives when filters and real indexes exist, so the first public search cannot bypass tenant scope.

## 6. Phase 3 — Ingestion through chunk persistence

**Objective:** A large file becomes chunk rows without loading the whole file into one memory buffer.

**Build:**

- Document and chunk tables, ingestion jobs
- Presigned upload, complete, status, delete
- Celery pipeline: parse → chunk → write batches
- Parsers: text, markdown, HTML (extract text), PDF text layer, DOCX
- Chunker: structure-aware windows, configured tokens and overlap
- Document state machine and retry from the last stage
- Reconciler for stale `uploaded` or stuck `running` jobs
- UI: upload, progress, error stage

**Exit checks:**

- A fixture larger than a typical worker buffer (proposal: a generated 50 MB text or PDF with a text layer) is ingested while a test samples process memory or, if that is too brittle, asserts the parser is an iterator and the largest single read is bounded by a configured window. Record which check was used.
- Chunk count for a known fixture matches a hand-computed expectation
- Retrying a failed job does not duplicate `(document_id, index_version, chunk_index)`
- Encrypted or image-only PDF becomes `failed` with `error_stage` set, and no queryable chunks
- API process test: the upload route does not read the body of a presigned object

**Failure:** A parser implementation that joins all pages into one string before chunking. That fails the phase even if tests on tiny files pass.

**LLM and indexes:** Still absent. Chunks exist only in PostgreSQL. That is complete for this phase.

## 7. Phase 4 — Hybrid retrieval on real indexes

**Objective:** Ready documents are searchable with the ported pipeline, tenant filters, and candidate-then-rerank.

**Build:**

- Qdrant collection and OpenSearch index as specified
- Embed and upsert tasks; both indexed flags; publish version
- Query endpoint for `hybrid`, `vector`, and `bm25` with `generate: false`
- Load chunk text from PostgreSQL for the candidate ids before rerank
- Drop missing ids and count them
- Caps enforced on overrides
- Rebuild path for an embedding or chunk-profile change without dropping the published version early
- UI: query box, ranked citations, score type labels, timings

**Exit checks:**

- Integration test on Compose: two organizations with the same query text cannot see each other’s chunks
- A document in `indexing` is absent from results
- Reranker mock records a call count equal to the fused pool size, and that size is ≤ the cap
- Deleting a document removes it from a subsequent query
- Golden smoke import of the 20 reference passages returns stable ids and can run the four methods
- Stage timings are present on the response

**Failure:** Any search helper that omits `organization_id` or `index_version`. Treat that as a release blocker, not a cleanup task.

**Still out of this phase:** LLM calls, Redis answer cache, streaming.

## 8. Phase 5 — Answers, citations, cache, stream

**Objective:** Optional grounded generation on top of a finished retrieval pack.

**Build:**

- Context packer with token budget and overlap suppression
- `LanguageModel` port, OpenAI-compatible adapter, fake adapter
- Server-built citations
- SSE endpoint
- Redis cache with the specified key
- Empty-evidence path does not call the model
- LLM timeout returns passages with `answer.status: unavailable`

**Exit checks:**

- Fake-model test: citation chunk ids are exactly the packed ids
- Prompt fixture test: the model input contains packed text and does not contain a chunk that failed the filter
- Cache test: a second query hits the cache; a published version bump misses
- Cache test: organization B does not receive organization A’s cached payload
- Browser check: a streaming query shows citations and then growing answer text
- Browser check: provider configured to fail still shows citations

**Failure:** Parsing citation ids out of free-form model text as the only citation source.

**Human gate:** None beyond authenticated use. Generation is reversible in the sense that it does not write corpus data. It does spend provider money, so `generation_enabled` and a per-environment provider key stay off in local defaults.

## 9. Phase 6 — Measure and operate

**Objective:** The system can show how it behaves. It still does not claim a universal scale.

**Build:**

- `retrieval_events` writes on every query
- Analytics endpoints
- Evaluation datasets, cases, worker runs, metric rows
- Grafana dashboards for stage latency, ingestion lag, errors, queue depth
- OpenTelemetry spans for the query stages and ingestion stages
- Locust file: login, query mix, and a separate ingestion scenario
- One written benchmark note checked into `docs/benchmarks/` when a run is actually executed (that directory is created with the first real run, not with invented numbers)

**Exit checks:**

- An evaluation run on a dataset of at least the reference 8 queries, imported onto chunk ids, completes and matches metric unit tests on a canned ranking
- A dashboard panel exists for rerank latency distinct from vector latency
- Locust run recorded with: date, git revision, chunk count, hardware, users, duration, failure ratio, p50, p95
- Log sample review: info logs for a query contain ids and timings and do not contain chunk text
- Query-text expiry job nulls `query_text` past the retention timestamp

**Failure:** A README badge or UI hero number with no matching benchmark note.

## 10. Later work, each needing its own short design note

| Item | Why it waits |
|---|---|
| Parent-child chunks | Schema has `parent_chunk_id`. Use it after first-pass chunking quality is measured |
| OCR | Different cost and failure mode from text-layer PDF |
| Additional LLM providers | Add adapters once the port is stable |
| Per-organization Qdrant collections | Only if the threat model outgrows shared collections plus RLS |
| Split embed/rerank onto a GPU service | Only after a Phase 6 report shows API or worker contention |
| Email invitations, SSO | Not required to prove the retrieval architecture |
| Ingestion SSE | Polling is enough until it shows up in latency or support pain |

## 11. Test strategy by layer

| Layer | What it proves | When it runs |
|---|---|---|
| Unit | RRF, metrics, caps, chunk windowing, authz decisions, cache keys | Every CI run, no Docker |
| Parity | Reference fusion and metric cases | Every CI run |
| Integration | RLS, ingestion state machine, Qdrant and OpenSearch filters, query API | CI job with Compose or a marked nightly if too slow; at least once per phase exit |
| UI | Sign-in, upload status, query, stream | Phase exit, browser |
| Load | Latency under concurrency | Phase 6, manual or scheduled, always written up |
| Model-backed | Real MiniLM encode and cross-encoder on a tiny set | Optional, not the default CI gate |

Reference CI installed NumPy, rank-bm25, and pytest without sentence-transformers. Keep that property for the default backend test job.

## 12. Failure handling to implement with each phase

Do not leave these as a final hardening pass.

| Phase | Retry | Fallback | Escalation |
|---|---|---|---|
| 1 | DB connection retry on startup only | Ready fails | Log and 503 |
| 3 | Celery retry on transient parse I/O; no retry on unsupported format | Document `failed` | Attempt cap, `error_stage` visible |
| 4 | Upsert retry; idempotent ids | Fail the query if either index errors | `dependency_unavailable` with `stage` |
| 5 | One LLM retry inside the timeout | Return citations without an answer | `answer.status: unavailable` |
| 6 | Analytics insert failure does not fail the user query after the answer is ready | Drop the event, increment a counter | Alert on event-write error ratio |

## 13. Suggested implementation order inside a phase

For each phase:

1. Write the exit-check test that fails.
2. Add schema or ports.
3. Implement the smallest path that passes.
4. Add the UI or worker behavior the check names.
5. Run the exit checks and record the command and result in the phase PR.

That order is the verification rule for this project: a phase is not done because the code was written.

## 14. Risks during delivery

| Risk | Watch for | Response |
|---|---|---|
| Rebuilding the reference pipeline from scratch and drifting the math | New RRF code without parity tests | Port and test first (Phase 2) |
| Indexing files instead of chunks | Vector count ≈ file count on a PDF-heavy fixture | Phase 4 report includes chunks per file |
| Blocking the event loop with PyTorch | Query latency cliffs under modest concurrency | Phase 4/5 review of where encode and rerank run |
| Dual-index bugs | Hits in one engine only | Flags and the missing-chunk counter |
| Scope creep into microservices | Extra deployable services in Compose | Reject unless a Phase 6 number justifies them |
| Treating the 20-passage set as proof | Evaluation UI without dataset name | API `note` field and benchmark template |

## 15. Approval checklist

Reviewers can approve the pack by confirming:

- [ ] Modular monolith with an API process and a worker process is the right first shape
- [ ] Reference RRF, metrics, and rerank-after-candidates will be ported, not redesigned
- [ ] In-memory NumPy and `rank-bm25` indexes will not be the production stores
- [ ] Chunks are the search documents; PostgreSQL holds chunk text
- [ ] Tenant isolation is session organization plus RLS plus mandatory index filters
- [ ] Hybrid search fails closed if one index is down
- [ ] Retrieval overrides above caps are rejected
- [ ] Citations are built by the server from the packed chunks
- [ ] Capacity language waits for a written benchmark
- [ ] Phase exit checks above are acceptable gates

After that checklist is accepted, Phase 1 is the first implementation work.
