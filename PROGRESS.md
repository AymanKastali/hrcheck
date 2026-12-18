# Progress

Tracks where hrcheck is against the [build order in STACK.md §8](STACK.md#8-build-order).

**One task = one PR.** Name the task ID in the PR title (e.g. `2.3 Section splitter`), tick it and add a line to the log in a commit on the task's own branch, before the PR is merged.
**Task size:** one working feature with its tests, usually 2–4 source modules, reviewable in one sitting (a few hundred changed lines). Not a single function (3.1–3.3 were too small), not a whole section. If a task outgrows one PR, split it here first.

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
- [x] 1.6 `migrate` service that runs `alembic upgrade head` once; other app services wait on it (each adds the `depends_on` when it lands: 2.7, 4.2, 7.1)
- [x] 1.7 `make up` / `make down` and a smoke test that every service reports healthy (#19)

## 2. Ingestion

- [x] 2.1 Document metadata model (#8; reduced to the policy name in 2.9)
- [x] 2.2 Docling parsing of a text PDF / DOCX into its document tree, OCR off; fixture handbook in `tests/fixtures`
- [x] 2.3 Section splitter on the Docling tree: section path, page numbers, size limits (under ~900 tokens, see STACK.md TEI settings); unit tests on the fixture (#13)
- [x] 2.4 Forbidden-content guard (#16; removed in 2.9)
- [x] 2.5 Embedding client for the `embed` service, batched, with retries (#14)
- [x] 2.6 Chunk repository: save a document's chunks with embeddings in one transaction; re-ingesting replaces it (#15)
- [x] 2.7 Celery app and `ingest_document` task wiring 2.2 → 2.6; `worker` service in Compose with `uploads` volume (#17)
- [x] 2.8 `make ingest FILE=...` (or CLI) to queue a document; end-to-end test on the fixture (#22)
- [x] 2.9 Simplify: documents carry only a policy name; content guard removed; later tasks trimmed

## 3. Hybrid search and reranking

- [x] 3.1 Vector search query (pgvector, top-k)
- [x] 3.2 Keyword search query (Postgres full-text)
- [x] 3.3 Reciprocal Rank Fusion of both result lists (pure function, unit-tested)
- [x] 3.4 Reranked retriever: rerank client for the `rerank` service (top 20 → keep 6) and `PolicyRetriever(BaseRetriever)` combining 3.1–3.3 and the reranker, returning LangChain `Document`s with citation metadata

## 4. Grounding with refusals

- [x] 4.1 Grounded answer: Pydantic answer schema (sentences, each with chunk ID and exact quote); `ChatOllama` + `with_structured_output()` call with the grounding prompt; quote match (whitespace-normalized exact match against the cited chunk) drops failing sentences, refuses with "not covered in your HR policies" when nothing survives, appends "for your specific case, contact HR"
- [x] 4.2 FastAPI `api` service: `POST /ask` returning cited sentences or a refusal; Compose service bound to `127.0.0.1:8000`; e2e test: one answered and one refused question on the fixture handbook
- [x] 4.3 Sample policy set: five Larkspur Logistics (fictional UAE employer) policy PDFs in `policies/` (PDFs only, as an HR team provides them), loaded with `make ingest-samples` (added after the original build order, at the owner's request)
- [x] 4.4 Refuse "not covered" answers: the model can answer an uncovered question with a sentence saying the policies don't cover it, quoting an unrelated section, and the quote match lets it through instead of refusing (found by 4.3's e2e refusal test, now `xfail`; remove the mark when fixed)
- [ ] 4.5 Same headings in the worker as locally: on the same PDF and Docling 2.159.0, the worker container detects about half the section headings found locally (Larkspur Leave Policy 8 sections vs 17, fixture handbook 6 vs 9), so citations stop at chapter level; find the cause (layout model or hardware path) and make the CI parsing tests catch it
- [ ] 4.6 `ollama` stays under its memory limit: during repeated e2e runs (about 20 answers) it was OOM-killed at its 4 GB limit (exit 137, context checkpoints of ~50 MB each piling up) and, with no restart policy, stayed down; cap or free the checkpoints, or raise the limit, and decide on a restart policy

## 5. Question set and evals

- [ ] 5.1 ~30 HR questions on the fixture handbook with expected sections, including ones that must be refused (YAML in `evals/`), and citation-correctness and refusal metrics as pytest tests against the running stack (`e2e` marker); record the results

## 6. LangGraph agent loop

- [ ] 6.1 LangGraph agent: `search_policies` as a LangChain `@tool`; graph retrieve → answer → ground with `ToolNode`, capped at 4 LLM calls per question; `POST /ask` switched to it; evals must not regress

## 7. Streamlit UI

- [ ] 7.1 `ui` service: question box calling the API, answers with per-sentence citations and the refusal state, and an upload page to queue new documents

## 8. Langfuse tracing

- [ ] 8.1 Langfuse: `langfuse`, `langfuse-worker`, `clickhouse`, `minio` services (Langfuse DB in the shared Postgres, Redis shared) and the agent run traced with the LangChain callback: LLM calls, retrieval, grounding drops, latency

## Log

Newest first. One line per merged PR: date, task ID, what landed, PR.

- 2026-12-18: 4.4 refuse "not covered" answers: `DraftAnswer` gets a required first field `sections_answer_question` (the model decides coverage before writing any sentence; a unit test pins the field order in the request schema); `PolicyAnswerer` refuses whenever it is false, even if the model still wrote sentences whose quotes match; prompt rules: decide coverage first, never write a sentence saying the policies don't cover something; the `answer grounded` log line carries `sections_answer_question` (`None` when no sections, so no model call); no text heuristics, second model call or score threshold; both 4.4 `xfail` marks removed and the samples' refusal test asks three uncovered questions (dog, gym membership, company car for personal trips, the last next to the travel policy's own-car rules); `make test-e2e` passed twice (11/11 each): all 8 uncovered answers refused by the model's own `false` with no sentences drafted, every covered question answered; refusals about 3.6 s, answers 4 to 12.5 s; no prompt adjustment needed. Seen while testing: after a laptop suspend CUDA failed on the host (`cuInit` 999), so `ollama` fell back to CPU and was OOM-killed loading the model at its 4 GB limit (fixed by reloading `nvidia_uvm`; relevant to 4.6); a local, git-excluded `compose.override.yaml` that publishes Postgres fails `test_only_the_api_publishes_a_port_on_loopback` locally, CI unaffected
- 2026-12-18: 4.3 sample policy set: five 6-page PDFs for the fictional UAE employer Larkspur Logistics LLC (Leave; Working Hours and Remote Work; Travel and Expenses; Code of Conduct and Disciplinary; Probation, Performance and End of Service), figures checked against Federal Decree-Law No. 33 of 2021, each with its `policy_name` `.json`, committed as PDFs only (as an HR team provides them; no source or generator kept); `make ingest-samples` queues all five and stops at the first failure; CI parses each PDF and checks its pinned section, pages and metadata; e2e asks one question per policy (all answered from the right policy) and one uncovered question (`xfail`, see 4.4); e2e helpers take any document (`QueuedIngest`, `ingest_samples`, shared `ask`), and the 4.2 ask test now asks a question only the handbook answers ("Does Example Corp provide a monitor?": with the samples loaded, its annual leave question was answered from Larkspur) and requires the handbook's run-unique policy name, not a section path (the worker loses the handbook's `4.2 Equipment` heading, see 4.5); `ollama` OOM-kill logged as 4.6; for 5.1: the samples stay loaded and share the database with the eval handbook, competing for the 6 retrieved sections; worker heading gap logged as 4.5 (#34)
- 2026-12-18: 4.2 clean-code review (`/clean-code:review --fix`, plugin v0.7.0) of the 4.2 `src/` files: `AskServices` → `QuestionAnswerer` (`open_question_answerer`), `EmbeddingClient.from_settings` → `for_ingestion`, read-only 503 table, plain route and middleware registration, worker passes settings down and times with `perf_counter`, access-log filter steps named; no behaviour change
- 2026-12-18: 4.2 `POST /ask` in the new `api` package (`api/app.py`, `api/services.py`, `python -m hrcheck.api`): question stripped, 1–1000 characters, no control characters except tab/newline/CR, extra fields rejected → else `422` without the input echoed; `200` body is 4.1's `GroundedAnswer` unchanged (a refusal is a `200`); answer model, embed or database failure → `503` "The HR assistant is temporarily unavailable. Try again in a minute." with one warning naming the part and error class; anything else → `500` "Internal error." logged with error class and raise location only, never the message or traceback; the question is in no log line; one info line per answer with duration and refused; `GET /health` liveness only; the question's embed client makes one attempt with a 10 s timeout; services built once per process in the lifespan and closed at shutdown; engine construction moved to `storage/database.py` (`create_database_engine`), shared with the worker; Compose `api` service on `127.0.0.1:8000` (the only published port), 2 GB, waits on migrate, postgres, embed, rerank, ollama; `fastapi` and `uvicorn` added; e2e helpers moved to `tests/e2e/stack.py` and `conftest.py`; e2e on the real model: answered 6.7 s (4 of 4 sentences grounded), refused 1.6 s, no prompt change; the first answer on a new `ollama` container took 57 s (model load plus the GPU's first-use kernel compile), so `ollama` now warms the model before it is healthy, keeps it loaded (`OLLAMA_KEEP_ALIVE=-1`) and keeps compiled kernels on an `ollama-gpu-cache` volume: first answer about 8 s; engine connect timeout 5 s, question statements limited to 10 s; text-free 503 reasons logged; 422 no longer echoes extra field names; access log keeps only routed paths without query strings, any other path logged as `<unrouted>` (#32)
- 2026-12-18: 4.1 `PolicyAnswerer` in the new `grounding/grounded_answer.py`: one `ChatOllama` call (`temperature` 0, `num_ctx` 8192, at most 1024 generated tokens, thinking off, structured output `json_schema` against `DraftAnswer` in `grounding/answer_schema.py`), then quote match (`grounding/quote_match.py`: whitespace-normalized, case-sensitive substring of the cited section; a sentence citing a section it was not given is dropped); nothing left → refusal "This is not covered in your HR policies."; every answer, refusal included, closes with "For your specific case, contact HR."; every model failure (connection, timeout, HTTP error, model not pulled, output not matching the schema) raises `AnswerGenerationError` carrying only the error class or HTTP status, one attempt, no retries; no question, section text or model output in logs or errors; new setting `ANSWER_TIMEOUT_SECONDS` (default 60); `langchain-ollama` added; the live-model e2e check moved to 4.2
- 2026-12-18: 3.4 `PolicyRetriever(BaseRetriever)` in `retriever/policy_retriever.py`: embeds the question, runs vector and keyword search (20 each) in one short-lived session, fuses by rank, reranks the top `RERANK_CANDIDATE_COUNT` with the new `RerankClient` (`retriever/reranking.py`, one attempt, no retries, every failure a `RerankError`) and keeps 6 as LangChain `Document`s (`id` = chunk ID; metadata chunk ID, policy name, section path, pages as plain JSON types); a failed rerank falls back to the fused order with a warning; embed and database errors propagate; no question or text in logs or errors; new settings `RERANK_TIMEOUT_SECONDS` (default 15) and `RERANK_CANDIDATE_COUNT` (1–32, default 20); `langchain-core` added
- 2026-12-18: 3.3 `fuse_by_reciprocal_rank(*ranked_lists)` in the new `retriever/rank_fusion.py`: pure function, each chunk scores `1 / (60 + rank)` per list (rank from 1), summed; every distinct chunk once, best first, ties by chunk ID; no limit (3.5 takes the top 20); pytest moved from the commit hook to a pre-push hook and the image build out of the hooks into its own CI step (`make image`); `make lint` runs both hook stages; rerun `make install` for the push hook. CI builds the image in its own job beside `make lint`, with layers cached in GitHub Actions; tests share one Postgres container per run instead of one per module (suite 52 s → 41 s locally); remaining tasks regrouped into moderate ones (3.4–8.1, 15 → 7)
- 2026-12-18: 3.2 `search_by_keywords(session, question, *, limit)` in `storage/chunk_search.py` returns up to `limit` `ChunkMatch`es whose text shares any stemmed word with the question (`plainto_tsquery` with `&` swapped for `|`), best `ts_rank` first, ties by chunk ID; stop-word-only questions return `[]`; the `english` config is named once (`TEXT_SEARCH_CONFIG`) for the column and the query; clean-code review now runs as `/clean-code:review <src files> --fix` before the merge
- 2026-12-17: 3.1 `search_by_vector(session, query_embedding, *, limit)` in `storage/chunk_search.py` returns up to `limit` `ChunkMatch`es (chunk ID, policy name, section path, pages, text) across all documents, nearest first by cosine distance (the HNSW index's operator); read-only, uses the caller's session
- 2026-12-17: 2.9 scope cut to a simple demo: documents carry only `policy_name` (migration keeps the latest-ingested version of each policy), re-ingesting a name replaces it; content guard, its fixtures and `pydantic-extra-types` removed; HHEM, DeepEval, the conflict check, cross-references, jump-to-citation, profile filters and the 150-question set dropped from the plan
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
