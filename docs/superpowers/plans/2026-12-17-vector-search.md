# 3.1 Vector search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Filtered pgvector top-k search over chunks.

**Spec:** [docs/superpowers/specs/2026-12-17-vector-search-design.md](../specs/2026-12-17-vector-search-design.md)

**Before starting:** 2.9 is merged, and this branch is rebased on `main`.

### Task 1: `search_by_vector`

**Files:**
- Create: `src/hrcheck/storage/chunk_search.py`
- Create: `tests/storage/test_chunk_search.py`
- Modify: `PROGRESS.md` (tick 3.1, add its log line)

**Produces:** `Asker(country: str, employee_group: EmployeeGroup, today: date)`, `ChunkMatch(chunk_id: int, policy_name: str, version: str, section_path: tuple[str, ...], page_start: int | None, page_end: int | None, text: str)`, and `search_by_vector(session: Session, query_embedding: Sequence[float], asker: Asker, *, limit: int) -> list[ChunkMatch]`.

- [ ] **Step 1: Write the failing tests.** Use the `session` fixture and store documents with `save_document`. Use the helpers in `tests/storage/test_chunk_repository.py` as a model. To control distances, give each section its own vector, for example one-hot vectors with a query near one of them.
  - `test_returns_nearest_first_up_to_limit`
  - `test_excludes_other_countries`
  - `test_keeps_own_group_and_everyone_only`
  - `test_reads_the_version_in_force`: v1 effective 2026-01-01 and v2 effective 2026-03-01. On 2026-02-15 only v1's text is returned. On 2026-03-01 only v2's. On 2025-12-31 the result is `[]`.
- [ ] **Step 2: Check they fail.** Run `uv run pytest tests/storage/test_chunk_search.py`. Expected: an ImportError.
- [ ] **Step 3: Implement.** The in-force documents are a subquery: `SELECT DISTINCT ON (policy_name) ... WHERE country = :country AND effective_date <= :today ORDER BY policy_name, effective_date DESC, id DESC`. Join `chunks` to it and keep only documents whose groups overlap the asker's group or `everyone` (`employee_groups.overlap([...])`). Order by `Chunk.embedding.cosine_distance(query_embedding)` and apply `.limit(limit)`. Map each row to a `ChunkMatch`.
- [ ] **Step 4: Check they pass.** Run `uv run pytest tests/storage/test_chunk_search.py`, then `make lint`. Expected: everything passes.
- [ ] **Step 5: Commit.** Commit the code, the tests and the PROGRESS.md update: tick 3.1 and add the log line.
