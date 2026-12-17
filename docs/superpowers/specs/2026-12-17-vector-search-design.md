# 3.1 Vector search

Task 3.1 in [PROGRESS.md](../../../PROGRESS.md). Depends on 2.9 (name-only documents).

## Goal

`search_by_vector(session, query_embedding, *, limit)` returns up to `limit` chunks from all stored documents, nearest first by cosine distance (`<=>`, the HNSW index's operator).

## What gets built

`src/hrcheck/storage/chunk_search.py`, next to `chunk_repository.py`. 3.2 adds keyword search to the same module.

- `ChunkMatch`: a frozen dataclass with `chunk_id`, `policy_name`, `section_path`, `page_start`, `page_end` and `text`. 3.2 returns the same type.
- `search_by_vector(...) -> list[ChunkMatch]` only reads. It uses the caller's session and never commits.

## Tests

`tests/storage/test_chunk_search.py` runs against the testcontainers Postgres, with documents stored by `save_document`:

- Results are nearest first, and `limit` caps them.
- Every `ChunkMatch` field comes from the stored chunk and its document, including `None` pages.
- With nothing stored, the result is `[]`.

Out of scope: embedding the question, keyword search, fusion, reranking and the LangChain retriever (3.2–3.5).
