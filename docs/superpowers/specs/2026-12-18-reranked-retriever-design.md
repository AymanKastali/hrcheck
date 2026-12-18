# 3.4 Reranked retriever

Task 3.4 in [PROGRESS.md](../../../PROGRESS.md). Depends on 2.5 (`EmbeddingClient`), 3.1 and 3.2
(`search_by_vector`, `search_by_keywords`, `ChunkMatch`) and 3.3 (`fuse_by_reciprocal_rank`).

## Goal

One call turns a question into the 6 policy sections most likely to answer it, as LangChain
`Document`s that carry everything a citation needs. The agent (6.1) wraps it in the
`search_policies` tool, and the grounding step (4.1) cites the chunk IDs it returns.

Pipeline: embed the question → vector search and keyword search (20 each) → fuse by rank (3.3) →
rerank the top 20 fused chunks with the `rerank` service → keep the best 6.

## What gets built

### `src/hrcheck/retriever/reranking.py`: `RerankClient`

A synchronous httpx client for the TEI `rerank` service, shaped like `EmbeddingClient` (owns its
`httpx.Client`, context manager, `close()`, `from_settings(settings, transport=None)`).

- `rerank(question: str, texts: Sequence[str]) -> list[int]`: the indexes of `texts`, most
  relevant first. Rejects a single `str` for `texts` with `TypeError`, as `embed` does.
- One `POST /rerank` with `{"query": question, "texts": [...], "truncate": true}`. `truncate` is
  explicit so an over-long section is cut instead of rejected (sections stay under ~900 tokens, so
  it should not happen).
- The response (`[{"index": int, "score": float}, ...]`) is validated with a pydantic
  `TypeAdapter` with `hide_input_in_errors=True`, then sorted by score, highest first (TEI already
  sorts; the client doesn't rely on it). It must hold each index from `0` to `len(texts) - 1`
  exactly once.
- **One attempt, no retries.** Reranking runs while a person waits on the 25 s answer budget, and
  a failed rerank has a cheap fallback (below), so retrying would only spend the budget. Timeout
  from `RERANK_TIMEOUT_SECONDS`.
- Every failure is a `RerankError` (one class): transport errors, timeouts, any error status, a
  malformed or incomplete response. Messages carry the error class or HTTP status only. TEI's error
  body is never included, since it can quote the input.
- An empty `texts` returns `[]` without a request.

### `src/hrcheck/retriever/policy_retriever.py`: `PolicyRetriever(BaseRetriever)`

A `langchain_core.retrievers.BaseRetriever` subclass (pydantic fields,
`arbitrary_types_allowed`):

- Fields: `session_factory: sessionmaker[Session]`, `embedding_client: EmbeddingClient`,
  `rerank_client: RerankClient`, `rerank_candidate_count: int`.
- `_get_relevant_documents(question, *, run_manager)`:
  1. Embed the question (`embedding_client.embed([question])[0]`).
  2. In one short-lived session (`with session_factory() as session:`, read-only, closed before
     reranking so no connection is held during the slow call): `search_by_vector` and
     `search_by_keywords`, each with `limit=SEARCH_LIMIT` (20).
  3. `fuse_by_reciprocal_rank(vector_matches, keyword_matches)`, take the first
     `rerank_candidate_count`.
  4. No candidates → return `[]` without calling the reranker.
  5. `rerank_client.rerank(question, [c.text for c in candidates])`, reorder, keep the first
     `KEPT_SECTION_COUNT` (6).
  6. On `RerankError`: log a warning (`"rerank failed, using fused order"` with the failure
     message, never the question or texts) and keep the first 6 of the fused candidates instead.
     Only `RerankError` is caught.
- An `EmbeddingError` or a database error propagates: without the question's vector or the
  database there is nothing to fall back to. The API (4.2) turns it into an error response.
- Each kept chunk becomes a `Document`:
  - `id=str(chunk_id)`, `page_content=text`
  - `metadata={"chunk_id": int, "policy_name": str, "section_path": list[str], "page_start":
    int | None, "page_end": int | None}`: plain JSON types, so tools and traces (6.1, 8.1)
    can serialise them.
- One info log per call: candidate count, kept count, whether the fallback was used. No question
  or text.
- Sync only. `BaseRetriever`'s default async path runs the sync one in an executor, which is
  enough for the API (4.2).

`SEARCH_LIMIT = 20` and `KEPT_SECTION_COUNT = 6` are module constants from STACK.md ("reranks
top 20 → keeps 6"). 6 sets the size of the grounding prompt, which is a product decision and not
something an operator tunes.

### Settings

In `Settings`, and documented in `.env.example`:

- `RERANK_TIMEOUT_SECONDS`: `PositiveFloat`, default `15.0`. 20 sections measured 9 s on the
  laptop (STACK.md TEI settings), so this leaves headroom while staying inside the 25 s budget.
- `RERANK_CANDIDATE_COUNT`: integer `1`–`32` (TEI's `MAX_CLIENT_BATCH_SIZE`, the existing
  `TEI_MAX_CLIENT_BATCH_SIZE` constant), default `20`. A setting because STACK.md §7 says to rerank
  fewer than 20 if the real timing eats too much of the budget. Operators tune that per machine.
  Set below 6, it returns fewer than 6 sections, which is fine (my call: no minimum of 6).

### Dependency

`langchain-core` (the `BaseRetriever` and `Document` STACK.md names). Nothing else from LangChain.

`retriever` imports `storage`, `hrcheck.embedding` and `hrcheck.settings`. The layers contract
allows all three.

## Tests

`tests/retriever/test_reranking.py`, with `httpx.MockTransport`:

- Returns indexes best first, sorted by score even when the response isn't.
- Sends `query`, `texts` and `truncate: true` to `/rerank`.
- Empty `texts` → `[]`, no request.
- A `str` for `texts` → `TypeError`.
- `RerankError` on: a timeout, a connection error, HTTP 4xx and 5xx (no retry: one request
  made), a malformed body, a missing or repeated or out-of-range index.
- No error message or log line contains the question or a text.

`tests/retriever/test_policy_retriever.py`, against the testcontainers Postgres (chunks stored
with `save_document`, as in `test_chunk_search.py`), with an `EmbeddingClient` and a
`RerankClient` built on `httpx.MockTransport`. The retriever's `session_factory` is bound to the
test's rolled-back connection.

- `invoke(question)` returns the reranker's order, cut at 6, as `Document`s with the metadata
  above.
- Only the first `rerank_candidate_count` fused chunks are sent to the reranker.
- Rerank service failing → the fused order, cut at 6, and a warning log.
- No chunk matches → `[]` and no rerank request.
- An embed failure raises `EmbeddingError`.

`tests/test_settings.py`: the two new settings' defaults and bounds.

No new e2e test. Retrieval quality on the real stack is measured by the evals in 5.1.

## Out of scope

- A relevance-score threshold for refusing (4.1 refuses on failed quote matches instead).
- Scores in `Document` metadata, async clients, caching, retries on rerank.
- Wiring the retriever into a service. That happens in 4.2 and 6.1, which also build the
  `sessionmaker` and the clients for the `api` process.
- The embed client's timeout and retries (~6 min worst case) are tuned for ingestion. The API
  will need shorter ones; that belongs to 4.2.

## Builder's calls

- Names of private helpers, the log event wording, how the response is validated.
- Whether the `Document` conversion is a method or a module function.
