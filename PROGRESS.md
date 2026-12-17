# Progress

Tracks where hrcheck is against the [build order in STACK.md §8](STACK.md#8-build-order).

**One task = one PR.** Name the task ID in the PR title (e.g. `2.3 Section splitter`), tick it and add a line to the log in a commit on the task's own branch, before the PR is merged.
If a task turns out too big for one reviewable PR, split it here first.

Week-1 checks (model fit, reranker timing, image pins, memory limits) are tracked in [STACK.md §7](STACK.md#7-week-1-checks); run them as soon as step 1 is up.

## 0. Scaffolding

- [x] 0.1 Stack, tooling, CI and README (`2a7e4da`)
- [x] 0.2 Pre-commit runs everything CI runs (#1)

## 1. Docker Compose

- [x] 1.1 `compose.yaml` with `postgres` (pgvector) and `redis`: health checks, named volumes, memory limits, no host ports (#3)
- [x] 1.2 `ollama` service: GPU reservation, Ollama settings from STACK.md §4, `ollama-models` volume, pull `qwen3.5:9b` on first start (#4)
- [x] 1.3 `embed` and `rerank` TEI services with `hf-cache` volume and health checks (#5)
- [x] 1.4 Settings module (pydantic-settings): service URLs and answer model read from env; `.env.example`
- [x] 1.5 SQLAlchemy 2.0 models for documents and chunks (pgvector column, full-text column, tag columns) + Alembic setup (#9)
- [x] 1.6 `migrate` service that runs `alembic upgrade head` once; other app services wait on it (each adds the `depends_on` when it lands: 2.7, 4.7, 8.1)
- [x] 1.7 `make up` / `make down` and a smoke test that every service reports healthy (#19)

## 2. Ingestion

- [x] 2.1 Document metadata model: policy name, version, effective date, country, employee group (Pydantic) (#8)
- [x] 2.2 Docling parsing of a text PDF / DOCX into its document tree, OCR off; fixture handbook in `tests/fixtures`
- [x] 2.3 Section splitter on the Docling tree: section path, page numbers, size limits (under ~900 tokens, see STACK.md TEI settings); unit tests on the fixture (#13)
- [x] 2.4 Guard against forbidden content (personnel files, salaries, individual records): reject at upload with a clear error (#16)
- [x] 2.5 Embedding client for the `embed` service, batched, with retries (#14)
- [x] 2.6 Chunk repository: save a document's chunks with embeddings and tags in one transaction; re-ingesting a version replaces it (#15)
- [x] 2.7 Celery app and `ingest_document` task wiring 2.2 → 2.6; `worker` service in Compose with `uploads` volume (#17)
- [x] 2.8 `make ingest FILE=...` (or CLI) to queue a document; end-to-end test on the fixture (#22)

## 3. Hybrid search and reranking

- [ ] 3.1 Vector search query (pgvector, top-k) filtered by country and employee group
- [ ] 3.2 Keyword search query (Postgres full-text) with the same filters
- [ ] 3.3 Reciprocal Rank Fusion of both result lists (pure function, unit-tested)
- [ ] 3.4 Rerank client for the `rerank` service: top 20 → keep 6
- [ ] 3.5 `PolicyRetriever(BaseRetriever)` combining 3.1–3.4, returning LangChain `Document`s with citation metadata
- [ ] 3.6 Retrieval test on the fixture handbook: known questions return the right section in the top 6

## 4. Grounding with refusals

- [ ] 4.1 Pydantic answer schema: sentences, each with chunk ID and exact quote
- [ ] 4.2 `ChatOllama` + `with_structured_output()` answer call with the grounding prompt
- [ ] 4.3 Quote match: whitespace-normalized exact match against the cited chunk; drop failing sentences
- [ ] 4.4 HHEM-2.1-Open support check (pinned revision) in `transformers`; drop unsupported sentences
- [ ] 4.5 Keep / drop / refuse decision: refuse with "not covered in your HR policies" when nothing survives; append "for your specific case, contact HR"
- [ ] 4.6 Missing user profile (country / employee group): ask instead of answering
- [ ] 4.7 FastAPI `api` service: `POST /ask` returning cited sentences or a refusal; Compose service bound to `127.0.0.1:8000`

## 5. Question set and evals

- [ ] 5.1 First 50 HR questions with expected sections, including ones that must be refused (format: YAML or JSON in `evals/`)
- [ ] 5.2 Citation-correctness and refusal metrics as pytest tests
- [ ] 5.3 DeepEval with `gemma3:4b` as local grader; `evals` Compose service (on demand)
- [ ] 5.4 Grow the set to ~150 questions
- [ ] 5.5 Run evals in CI (or a documented manual gate if CI has no GPU) and record v1 targets: citations ≥ 90%, refusals ≥ 95%, ≤ 25 s

## 6. LangGraph agent loop

- [ ] 6.1 `search_policies` and `get_section` as LangChain `@tool`s
- [ ] 6.2 LangGraph graph: retrieve → answer → ground, with `ToolNode`, capped at 4 LLM calls per question
- [ ] 6.3 Cross-reference following: when a chunk points to another section, fetch it via `get_section`
- [ ] 6.4 Switch `POST /ask` to the agent; evals must not regress

## 7. Policy conflict check

- [ ] 7.1 Find candidate pairs: chunks on the same topic from different documents
- [ ] 7.2 LLM judge for contradiction, returning both quotes (structured output)
- [ ] 7.3 Surface conflicts in answers, citing both sources
- [ ] 7.4 Conflict test cases in the eval set (e.g. 20 vs 22 days of leave)

## 8. Streamlit UI

- [ ] 8.1 `ui` service: profile picker (country, employee group) and question box calling the API
- [ ] 8.2 Render answers with per-sentence citations and the refusal state
- [ ] 8.3 Jump-to-citation with `streamlit-pdf-viewer`: open the page and highlight the quote
- [ ] 8.4 Upload page for HR to queue new documents

## 9. Langfuse tracing

- [ ] 9.1 `langfuse`, `langfuse-worker`, `clickhouse`, `minio` services; Langfuse DB in the shared Postgres, Redis shared
- [ ] 9.2 Trace the agent run (LangChain callback): LLM calls, retrieval, grounding drops, latency
- [ ] 9.3 Check real memory against the ~14 GB fallback threshold (STACK.md §6)

## Log

Newest first. One line per merged PR: date, task ID, what landed, PR.

- 2026-12-17: 2.8 `make ingest FILE=... METADATA=...` checks both files on the host, then a one-off `worker` container validates the metadata JSON, stores the file under a `uuid4().hex` upload ID (atomic rename), queues `ingest_document` and prints `upload_id=… task_id=…`; any failure, Ctrl+C included, leaves nothing in `uploads`; Redis down fails in ~6 s. `make test-e2e` (`e2e` marker, skipped by CI) ingests the fixture handbook on the live stack and cleans up only after the job's final log line (~17 s warm). Not yet checked: first-run e2e time on empty model volumes; a paused Redis can still hang the command (#22)
- 2026-12-17: 1.7 `make up` (`docker compose up --build --detach --wait`, fails unless every service is healthy and `migrate` exits 0) and `make down` (keeps volumes); `worker` health check pings its own node over Redis; a compose test requires a health check on every long-running service. Not yet checked by hand: worker unhealthy when Redis stops, volumes kept after `make down` (#19)
- 2026-12-17: 2.7 Celery app and `ingest_document` task: parse → forbidden-content guard → split → embed → save; only embed outages and database errors retried (3×, 60/120/240 s); upload IDs validated; logs carry task and upload IDs, never text or paths; a bad setting stops the app instead of a default broker; Compose `worker` with `uploads` and `worker-models` volumes (#17)
- 2026-12-17: 2.4 forbidden-content guard `reject_forbidden_content`: rejects people tables with pay or personal data and filled-in employee records (two labels, one value with a digit); salary bands, blank forms and payslip explanations pass; no document text in errors or logs; payroll, payslip and salary-band fixtures (#16)
- 2026-12-16: 2.6 chunk repository: `save_document` stores a version and its chunks in one transaction; re-saving a `(policy_name, version)` keeps its id and replaces its chunks; chunk pages nullable for DOCX; no text or vectors in logs (#15)
- 2026-12-16: 2.5 synchronous httpx `EmbeddingClient` for the `embed` service: batches of `EMBED_BATCH_SIZE`, bounded retries with backoff on timeouts, 429 and 5xx, 1024-dim vectors checked, no text in logs; batch size and timeout not yet measured on the real container (#14)
- 2026-12-16: 2.3 section splitter on Docling's `HybridChunker`: heading path, page range, 800 bge-m3 tokens max, PDF heading depth from numbering, tables as Markdown rows; DOCX sections have no pages (2.6 must make the page columns nullable) (#13)
- 2026-12-16: 2.2 Docling parsing of text PDF and DOCX (OCR off, CPU-only torch), rejects unreadable, partial, oversized or text-free files; made-up handbook fixtures (#12)
- 2026-12-16: 1.6 one-shot `migrate` service (`alembic upgrade head` after a healthy `postgres`, no restart); the image now carries `pyproject.toml` and finds migrations as a package resource (#11)
- 2026-12-16: 1.5 `documents` and `chunks` SQLAlchemy models (pgvector HNSW cosine, generated `tsvector`), Alembic in `[tool.alembic]` with the first migration, testcontainers tests (#9)
- 2026-12-16: 2.1 `DocumentMetadata` (policy name, version, effective date, ISO country, employee groups from a fixed `EmployeeGroup` list) (#8)
- 2026-12-16: 1.4 pydantic-settings `Settings` (service URLs, answer model); Compose reads `POSTGRES_USER`, `POSTGRES_DB`, `ANSWER_MODEL` from `.env` (#6)
- 2026-12-16: 1.3 embed (bge-m3) and rerank (gte-reranker-modernbert-base, §6 fallback) TEI services, 1024-token batches, 2.5 GB limits (#5)
- 2026-12-16: 1.2 ollama service on the GPU, STACK.md §4 settings, qwen3.5:9b pulled on first start (#4)
- 2026-12-16: 1.1 compose.yaml with postgres and redis, health checks, limits, no host ports (#3)
- 2026-12-16: 0.2 Pre-commit runs everything CI runs (#1)
- 2026-12-16: 0.1 Scaffolded the repo: stack locked, tooling, CI, README
