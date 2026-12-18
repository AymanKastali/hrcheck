# 3.2 Keyword search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Postgres full-text top-k search over all chunks, any word matching.

**Spec:** [docs/superpowers/specs/2026-12-18-keyword-search-design.md](../specs/2026-12-18-keyword-search-design.md)

**Branch:** `3.2-keyword-search`, from `main` after 3.1 (#26).

### Task 1: `search_by_keywords`

**Files:**
- Modify: `src/hrcheck/storage/chunk_search.py`
- Modify: `tests/storage/test_chunk_search.py`
- Modify: `PROGRESS.md` (tick 3.2, add its log line)

**Produces:**
- `search_by_keywords(session: Session, question: str, *, limit: int) -> list[ChunkMatch]`

- [ ] **Step 1: Write the failing tests.** Reuse the existing fixtures and `save_document` helpers in `tests/storage/test_chunk_search.py`. Give sections text whose word overlap with the question is known.
  - `test_keywords_match_any_word`: a chunk that shares one of three content words is found
  - `test_keywords_rank_more_shared_words_first_up_to_limit`: chunks of about the same length, each word once, since `ts_rank` also grows with repeats and length
  - `test_keywords_match_word_stems`: "vacations" finds "vacation"
  - `test_keywords_skip_chunks_without_shared_words`
  - `test_keywords_stop_words_only_returns_nothing`
  - `test_keyword_match_carries_citation_fields`
  - `test_keywords_reject_limit_below_one`
- [ ] **Step 2: Check they fail.** Run `uv run pytest tests/storage/test_chunk_search.py`. Expected: an ImportError.
- [ ] **Step 3: Implement.** Build the query as `cast(func.replace(cast(func.plainto_tsquery("english", question), Text), "&", "|"), TSQUERY)` and filter on `Chunk.search_vector.op("@@")(query)`. Order by `func.ts_rank(Chunk.search_vector, query).desc()`, then `Chunk.id`. Move the citation-column `select(...)` and the `limit` check out of `search_by_vector` into helpers that both functions use; `_to_chunk_match` stays shared. Keep the "Only the citation columns" comment on the shared select.
- [ ] **Step 4: Check they pass.** Run `uv run pytest tests/storage/test_chunk_search.py`, then `make lint`. Expected: everything passes, including the 3.1 tests.
- [ ] **Step 5: Commit** the code, the tests and the PROGRESS.md update.

### Task 2: Clean-code review with `--fix` (before the merge)

The branch changes `src/`, so it gets a clean-code review of the source alone, with the clean-code plugin v0.7.0 applying the fixes.

- [ ] **Step 1: Review and fix.** The owner runs `/clean-code:review src/hrcheck/storage/chunk_search.py --fix` (the command can't be started by the agent). Passing the changed `src/` file, not the PR, keeps docs, tests and config out of the review. To find the files if more change: `git diff --name-only main...HEAD -- src/`. The `clean-code:reviewer` agent reports. On `request changes`, the agent fixes the findings in the working tree, asks when a fix needs the owner's call, and runs the tests. It does not commit.
- [ ] **Step 2: Check.** Run `make lint`. Expected: everything passes.
- [ ] **Step 3: Commit** the fixes as new commits on this branch (`3.2 Review: ...`), one per kind of fix. Skip this if the verdict was `approve`.

### Task 3: PR

- [ ] **Step 1:** Push and open a PR titled `3.2 Keyword search query (Postgres full-text)`.
- [ ] **Step 2:** Wait for CI to pass, then stop and report the PR link and status. Don't merge without the owner's explicit go.
