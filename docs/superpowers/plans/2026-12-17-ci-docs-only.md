# CI docs-only skip Implementation Plan

**Goal:** docs-only PRs skip `pytest` and `docker-build` in CI.

**Spec:** `docs/superpowers/specs/2026-12-17-ci-docs-only-design.md`

### Task 1: Workflow

**Files:** Modify `.github/workflows/ci.yml`

- [ ] **Step 1:** Confirm prek honors `SKIP` locally (`SKIP=pytest,docker-build uv run prek run --all-files`).
- [ ] **Step 2:** `fetch-depth: 2` on checkout; a `pull_request`-only step that sets `docs_only` from `git diff --name-only --no-renames HEAD^1 HEAD`, failing closed; `SKIP` on `make lint` from it.
- [ ] **Step 3:** `make lint` passes (actionlint included).

### Task 2: Finish

- [ ] **Step 1:** Branch review, push, open the PR, wait for CI (full run), report. Do not merge.
- [ ] **Step 2:** After merge, confirm on the next docs-only PR that both hooks show `Skipped`.
