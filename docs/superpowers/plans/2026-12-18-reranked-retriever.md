# 3.4 Reranked Retriever Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `PolicyRetriever` that turns a question into the 6 best policy sections as LangChain `Document`s with citation metadata, reranked by the `rerank` service, falling back to the fused order when reranking fails.

**Architecture:** `RerankClient` (httpx, one attempt) in `retriever/reranking.py`. `PolicyRetriever(BaseRetriever)` in `retriever/policy_retriever.py` runs embed → both searches (20 each) → `fuse_by_reciprocal_rank` → top `rerank_candidate_count` → rerank → keep 6.

**Tech Stack:** httpx, pydantic `TypeAdapter`, `langchain-core`, SQLAlchemy sessions, structlog, pytest with `httpx.MockTransport` and testcontainers Postgres.

**Spec:** [docs/superpowers/specs/2026-12-18-reranked-retriever-design.md](../specs/2026-12-18-reranked-retriever-design.md)

**Branch:** `3.4-reranked-retriever`, from `main` after 3.3 (#29).

## Global Constraints

- No question or chunk text in any log line or error message. TEI's error body is never included.
- Rerank: one attempt, no retries. Only `RerankError` triggers the fallback.
- `SEARCH_LIMIT = 20`, `KEPT_SECTION_COUNT = 6` (module constants, not settings).
- `RERANK_TIMEOUT_SECONDS` default `15.0` (`PositiveFloat`); `RERANK_CANDIDATE_COUNT` `1`–`TEI_MAX_CLIENT_BATCH_SIZE` (32), default `20`.
- `Document` metadata holds plain JSON types: `chunk_id` int, `policy_name` str, `section_path` list[str], `page_start`/`page_end` int or None.
- ruff all rules, ty warnings as errors, no ignores; `make lint` is the gate.

## Review Focus

- A question with only stop words: keyword search returns `[]`, and vector results must still come back (Task 2 test).
- Fewer candidates than 6: all of them come back, reranked, with no padding or error (Task 2 test).
- Rerank timeout mid-question: it must fall back, not raise. Client side is a `RerankError` (Task 1), retriever side is the fallback (Task 2).
- TEI answers with extra fields (`text` when `return_text` is on): the client ignores them (Task 1 test).
- `RERANK_CANDIDATE_COUNT` below 6 returns fewer than 6 sections (Task 2 test).

---

### Task 1: `RerankClient` and its settings

**Files:**
- Create: `src/hrcheck/retriever/reranking.py`
- Create: `tests/retriever/test_reranking.py`
- Modify: `src/hrcheck/settings.py` (two fields after `rerank_url`), `.env.example` (comment block after the embed one), `tests/test_settings.py`

**Interfaces:**
- Produces:
  - `class RerankError(RuntimeError)`
  - `class RerankClient`: `__init__(self, http_client: httpx.Client)`, `from_settings(cls, settings: Settings, transport: httpx.BaseTransport | None = None) -> Self`, `rerank(self, question: str, texts: Sequence[str]) -> list[int]`, `close()`, context manager
  - `Settings.rerank_timeout_seconds: PositiveFloat = 15.0`, `Settings.rerank_candidate_count: RerankCandidateCount = 20` (`Annotated[int, Field(ge=1, le=TEI_MAX_CLIENT_BATCH_SIZE)]`)

- [ ] **Step 1: Write the failing tests.** In `test_reranking.py`, a helper builds a client on `httpx.MockTransport(handler)` with base URL `http://rerank`. Questions and texts are distinctive strings (e.g. `"secret question"`, `"secret text 0"`) so the log and error checks mean something.
  - `test_returns_indexes_best_first`: response `[{"index": 1, "score": 0.2}, {"index": 0, "score": 0.9}, {"index": 2, "score": 0.5}]` → `[0, 2, 1]`
  - `test_sends_question_texts_and_truncate`: the handler records the request; path `/rerank`, JSON `== {"query": q, "texts": [...], "truncate": True}`
  - `test_ignores_extra_response_fields`: entries with `"text": "..."` still parse
  - `test_no_texts_make_no_request`: `[]`, handler never called
  - `test_single_string_is_rejected`: `TypeError`
  - `test_failures_raise_rerank_error` (parametrized): `httpx.ReadTimeout`, `httpx.ConnectError`, HTTP 400, 429, 503; each makes exactly one request
  - `test_malformed_responses_raise_rerank_error` (parametrized): not JSON; `{}`; a missing index; a repeated index; index `3` for 3 texts; `score` not a number
  - `test_errors_and_logs_carry_no_text`: with `caplog` and `structlog.testing.capture_logs`, a 503 whose body echoes the texts; neither the question nor any text appears in `str(error)`, `caplog.text` or the captured events
  - `test_from_settings_uses_configured_url_and_timeout`
- [ ] **Step 2: Write the failing settings tests** in `tests/test_settings.py`, following the embed ones: defaults `15.0` and `20`; `RERANK_CANDIDATE_COUNT` `0` and `33` rejected, `32` accepted; `RERANK_TIMEOUT_SECONDS=0` rejected.
- [ ] **Step 3: Check they fail.** Run `uv run pytest tests/retriever/test_reranking.py tests/test_settings.py`. Expected: ImportError for the new module, and the settings tests fail.
- [ ] **Step 4: Implement.** Settings fields, with a one-line comment on why the candidate count is capped (TEI refuses larger requests) and why it is tunable (STACK.md §7). `.env.example` block in the same style as the embed one. In `reranking.py`, any `httpx.RequestError` (timeouts included) → `RerankError(type(error).__name__)`. Any `response.is_error` → `RerankError(f"HTTP {status}")`. Validation is a `TypeAdapter(list[RerankedText])` with `hide_input_in_errors=True`, where `RerankedText` is a small pydantic model with `index: int` and `score: float` (extra fields ignored). Check that the indexes are exactly `range(len(texts))`, then sort by score descending. The module docstring states the no-retry reason.
- [ ] **Step 5: Check they pass.** Run `uv run pytest tests/retriever/test_reranking.py tests/test_settings.py`, then `make lint`. Expected: all pass.
- [ ] **Step 6: Commit** (`3.4 Rerank client for the rerank service`).

### Task 2: `PolicyRetriever`

**Files:**
- Modify: `pyproject.toml`, `uv.lock` via `uv add langchain-core` (check it resolves on Python 3.14; if it doesn't, stop and report)
- Create: `src/hrcheck/retriever/policy_retriever.py`
- Create: `tests/retriever/test_policy_retriever.py`
- Modify: `PROGRESS.md` (tick 3.4, add its log line)

**Interfaces:**
- Consumes: `RerankClient`, `RerankError` (Task 1); `EmbeddingClient`, `EmbeddingError` (`hrcheck.embedding`); `search_by_vector(session, query_embedding, *, limit)`, `search_by_keywords(session, question, *, limit)`, `ChunkMatch` (`hrcheck.storage.chunk_search`); `fuse_by_reciprocal_rank(*ranked_lists)` (`hrcheck.retriever.rank_fusion`)
- Produces: `class PolicyRetriever(BaseRetriever)` with fields `session_factory: sessionmaker[Session]`, `embedding_client: EmbeddingClient`, `rerank_client: RerankClient`, `rerank_candidate_count: int`; used through `.invoke(question) -> list[Document]`. Constants `SEARCH_LIMIT = 20`, `KEPT_SECTION_COUNT = 6`.

- [ ] **Step 1: Write the failing tests.** Chunks are stored with `save_document` and `one_hot` vectors, as in `tests/storage/test_chunk_search.py` (import its helpers or copy the two small ones). `session_factory = sessionmaker(bind=connection, join_transaction_mode="create_savepoint")`. The embed `MockTransport` answers the question's vector. The rerank `MockTransport` records the texts it received and answers a chosen order.
  - `test_returns_reranked_documents_with_citation_metadata`: 8 matching chunks, rerank reverses them → 6 documents in reranked order. The first has `id == str(chunk_id)`, `page_content` == its text, and metadata `== {"chunk_id": ..., "policy_name": ..., "section_path": [...], "page_start": ..., "page_end": ...}`
  - `test_sends_only_top_candidates_to_reranker`: `rerank_candidate_count=3` with 8 matches → reranker got 3 texts, and 3 documents come back (this also pins "below 6 returns fewer")
  - `test_rerank_failure_falls_back_to_fused_order`: rerank answers 503 → the first 6 of `fuse_by_reciprocal_rank(...)`'s order, plus one warning event whose fields hold no question or text
  - `test_no_matches_return_nothing_without_reranking`: empty database and a stop-word question → `[]`, rerank handler never called
  - `test_stop_word_question_still_uses_vector_matches`: `"what is it?"` with stored chunks → documents come back
  - `test_fewer_candidates_than_kept_count_all_return`: 2 matching chunks → 2 documents
  - `test_embed_failure_raises`: embed answers 400 → `EmbeddingError`
- [ ] **Step 2: Check they fail.** Run `uv run pytest tests/retriever/test_policy_retriever.py`. Expected: ImportError.
- [ ] **Step 3: Implement.** `model_config = ConfigDict(arbitrary_types_allowed=True)`. `_get_relevant_documents(self, query: str, *, run_manager: CallbackManagerForRetrieverRun) -> list[Document]` follows the spec's steps 1–6. The session block closes before the rerank call. Use a module-level `_to_document(chunk: ChunkMatch) -> Document` for the conversion. Log one info event (`candidate_count`, `kept_count`, `reranked: bool`) and, on fallback, one warning with `failure=str(error)`.
- [ ] **Step 4: Check they pass.** Run `uv run pytest tests/retriever/`, then `make lint` and `make image` (`pyproject.toml` and `uv.lock` changed). Expected: all pass, import-linter included, and the image builds.
- [ ] **Step 5: Commit** the dependency, code, tests and PROGRESS.md update (`3.4 PolicyRetriever: hybrid search, fusion and reranking`). Log line: date, `3.4`, what landed (retriever, rerank client, fallback, two settings), PR number added when opened.

### Task 3: Clean-code review with `--fix` (before the merge)

- [ ] **Step 1:** Confirm the files with `git diff --name-only main...HEAD -- src/` (expected: `settings.py`, `retriever/reranking.py`, `retriever/policy_retriever.py`). The owner runs `/clean-code:review <those files> --fix` (the agent can't start it).
- [ ] **Step 2:** Run `make lint`. Expected: all pass.
- [ ] **Step 3:** Commit the fixes as new commits (`3.4 Review: ...`), one per kind of fix. Skip if the verdict was `approve`.

### Task 4: PR

- [ ] **Step 1:** Push and open a PR titled `3.4 Reranked retriever (hybrid search, RRF, rerank)`.
- [ ] **Step 2:** Wait for CI to pass, then stop and report the PR link and status. Don't merge without the owner's explicit go.
