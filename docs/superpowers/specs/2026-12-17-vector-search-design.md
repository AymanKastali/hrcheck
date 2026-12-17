# 3.1 Vector search

Task 3.1 in [PROGRESS.md](../../../PROGRESS.md).

## Goal

`search_by_vector(session, query_embedding, asker, *, limit)` returns up to `limit` chunks, nearest first (cosine distance, `<=>`), from the documents that apply to the asker:

- same country as the asker;
- the in-force version of each policy: the latest `effective_date` on or before `asker.today`, per policy name and country;
- `employee_groups` contains the asker's group or `everyone`.

Example: v1 is effective 1 January and v2 is effective 1 March. On 15 February search reads v1. From 1 March it reads v2.

## What gets built

`src/hrcheck/storage/chunk_search.py`, next to `chunk_repository.py`. 3.2 adds keyword search to the same module.

- `Asker`: frozen dataclass with `country: str`, `employee_group: EmployeeGroup` and `today: date`.
- `ChunkMatch`: frozen dataclass with `chunk_id`, `policy_name`, `version`, `section_path`, `page_start`, `page_end` and `text`. 3.2 returns the same type.
- `search_by_vector(...) -> list[ChunkMatch]`. It only reads, uses the caller's session and never commits.

Tests: `tests/storage/test_chunk_search.py`, against the testcontainers Postgres, with documents stored by `save_document`.

## Tests

- Results are nearest first, and `limit` caps them.
- Chunks from another country are excluded.
- Chunks for another group are excluded. `everyone` and the asker's own group are kept.
- With v1 (1 January) and v2 (1 March) stored: 15 February returns v1, 1 March returns v2, and a date before 1 January returns nothing.

## Notes

- Depends on 2.9 (country in the documents' unique key), which merges first.
- pgvector 1.0 keeps scanning the index until it has enough filtered rows (iterative scan is on by default), so no tuning is needed.
- Out of scope: embedding the question, keyword search, fusion, reranking and the LangChain retriever (3.2–3.5).
