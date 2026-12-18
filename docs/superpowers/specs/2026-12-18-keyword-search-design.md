# 3.2 Keyword search

Task 3.2 in [PROGRESS.md](../../../PROGRESS.md). Depends on 3.1 (`chunk_search.py`, `ChunkMatch`).

## Goal

`search_by_keywords(session, question, *, limit)` returns up to `limit` chunks from all stored documents whose text shares words with the question, best match first. It catches exact terms (policy names, "TOIL", "parental leave") that vector search can miss. 3.3 fuses its list with 3.1's.

## What gets built

In `src/hrcheck/storage/chunk_search.py`, next to `search_by_vector`:

- `search_by_keywords(...) -> list[ChunkMatch]`, read-only, on the caller's session, no commit. It rejects `limit < 1` the same way `search_by_vector` does.
- The question goes through `plainto_tsquery('english', ...)`. The `english` config matches the generated `chunks.search_vector` column, so the GIN index serves the query. The question is bound as a parameter and never put into the SQL text.
- **Any word matches (OR), not every word (AND).** `plainto_tsquery` joins words with `&`, so "How many vacation days do I get?" would only find chunks containing "many", "vacation", "days" *and* "get". The query swaps `&` for `|` before casting back to `tsquery`. Checked on `pgvector/pgvector:1.0.0-pg18`.
- Ordered by `ts_rank(search_vector, query)` descending, then `chunk_id` ascending so ties are stable. More shared words rank higher; the reranker (3.4) handles finer ordering.
- A question with only stop words or punctuation ("what is it?") becomes an empty query that matches nothing, so the result is `[]`, not an error.
- `search_by_vector` and `search_by_keywords` share the selected citation columns, the `limit` check and the row mapping. Each one only adds its own filter and ordering.

## Tests

In `tests/storage/test_chunk_search.py`, against the testcontainers Postgres, with documents stored by `save_document`:

- A chunk that shares only some of the question's words is found (OR semantics).
- Chunks with more matching words rank first, and `limit` caps the results.
- Stemming works: "vacations" finds "vacation".
- A chunk with no shared words is left out.
- A question with only stop words returns `[]`.
- Every `ChunkMatch` field comes from the stored chunk and its document.

## Out of scope

Fusion, reranking and the retriever (3.3–3.5). Phrase or prefix search, languages other than English, and per-document filters.

## Builder's calls

- The name `search_by_keywords`, and how the shared part with `search_by_vector` is factored.
- `ts_rank` normalization option: the default (0) is fine, since only the order is used.
