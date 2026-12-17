# 3.1 Vector search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** pgvector top-k search over all chunks.

**Spec:** [docs/superpowers/specs/2026-12-17-vector-search-design.md](../specs/2026-12-17-vector-search-design.md)

**Before starting:** 2.9 is merged, and this branch is rebased on `main`.

### Task 1: `search_by_vector`

**Files:**
- Create: `src/hrcheck/storage/chunk_search.py`
- Create: `tests/storage/test_chunk_search.py`
- Modify: `PROGRESS.md` (tick 3.1, add its log line)

**Produces:**
- `ChunkMatch(chunk_id: int, policy_name: str, section_path: tuple[str, ...], page_start: int | None, page_end: int | None, text: str)`
- `search_by_vector(session: Session, query_embedding: Sequence[float], *, limit: int) -> list[ChunkMatch]`

- [ ] **Step 1: Write the failing tests.** Use the `session` fixture and store documents with `save_document`, following `tests/storage/test_chunk_repository.py`. Give sections one-hot vectors so that distances to the query are known.
  - `test_returns_nearest_first_up_to_limit`
  - `test_match_carries_citation_fields`, including a section with `None` pages
  - `test_empty_index_returns_nothing`
- [ ] **Step 2: Check they fail.** Run `uv run pytest tests/storage/test_chunk_search.py`. Expected: an ImportError.
- [ ] **Step 3: Implement.** `select(Chunk, Document.policy_name)` joined on the document, ordered by `Chunk.embedding.cosine_distance(query_embedding)`, with `.limit(limit)`. Map each row to a `ChunkMatch`.
- [ ] **Step 4: Check they pass.** Run `uv run pytest tests/storage/test_chunk_search.py`, then `make lint`. Expected: everything passes.
- [ ] **Step 5: Commit** the code, the tests and the PROGRESS.md update.
