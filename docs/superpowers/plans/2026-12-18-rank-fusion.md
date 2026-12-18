# 3.3 Reciprocal Rank Fusion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One pure function that merges the vector and keyword result lists by rank.

**Spec:** [docs/superpowers/specs/2026-12-18-rank-fusion-design.md](../specs/2026-12-18-rank-fusion-design.md)

**Branch:** `3.3-rank-fusion`, from `main` after 3.2 (#28).

### Task 1: `fuse_by_reciprocal_rank`

**Files:**
- Create: `src/hrcheck/retriever/__init__.py` (empty)
- Create: `src/hrcheck/retriever/rank_fusion.py`
- Create: `tests/retriever/test_rank_fusion.py`
- Modify: `PROGRESS.md` (tick 3.3, add its log line)

**Produces:**
- `fuse_by_reciprocal_rank(*ranked_lists: Sequence[ChunkMatch]) -> list[ChunkMatch]`

- [ ] **Step 1: Write the failing tests.** A small helper builds a `ChunkMatch` from a chunk ID (other fields fixed). Compare results by `chunk_id`.
  - `test_chunk_in_both_lists_ranks_first`: `[1, 2]` and `[3, 2]` → `2` first
  - `test_single_list_keeps_its_order`: `[3, 1, 2]` → `[3, 1, 2]`
  - `test_chunk_in_both_lists_appears_once`
  - `test_equal_scores_ordered_by_chunk_id`: `[5]` and `[4]` → `[4, 5]`
  - `test_no_lists_or_empty_lists_give_nothing`: `()` and `([], [])` → `[]`
  - `test_two_lower_ranks_beat_one_top_rank`: `[A, X, B]` and `[Y, Z, B]` → B before A (pins the constant 60)
- [ ] **Step 2: Check they fail.** Run `uv run pytest tests/retriever/test_rank_fusion.py`. Expected: an ImportError.
- [ ] **Step 3: Implement.** Module docstring. `RANK_SMOOTHING = 60` (one-line comment: from Cormack et al. 2009; damps the gap between top ranks). Loop each list with `enumerate(ranked_list, start=1)`, add `1 / (RANK_SMOOTHING + rank)` to a score dict keyed by `chunk_id`, keep the first `ChunkMatch` seen per ID. Return the matches sorted by `(-score, chunk_id)`.
- [ ] **Step 4: Check they pass.** Run `uv run pytest tests/retriever/`, then `make lint`. Expected: everything passes, import-linter included (`retriever` → `storage` is allowed).
- [ ] **Step 5: Commit** the code, the tests and the PROGRESS.md update.

### Task 2: Clean-code review with `--fix` (before the merge)

The branch changes `src/`, so it gets a clean-code review of the source alone, with the clean-code plugin v0.7.0 applying the fixes.

- [ ] **Step 1: Review and fix.** The owner runs `/clean-code:review src/hrcheck/retriever/__init__.py src/hrcheck/retriever/rank_fusion.py --fix` (the agent can't start it). Confirm the list with `git diff --name-only main...HEAD -- src/`. It fixes findings in the working tree and does not commit.
- [ ] **Step 2: Check.** Run `make lint`. Expected: everything passes.
- [ ] **Step 3: Commit** the fixes as new commits on this branch (`3.3 Review: ...`), one per kind of fix. Skip this if the verdict was `approve`.

### Task 3: PR

- [ ] **Step 1:** Push and open a PR titled `3.3 Reciprocal Rank Fusion of both result lists`.
- [ ] **Step 2:** Wait for CI to pass, then stop and report the PR link and status. Don't merge without the owner's explicit go.
