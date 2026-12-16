# 2.5 Embedding client Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `EmbeddingClient.embed(texts)` returns one bge-m3 vector per text from the `embed` TEI service, batched, with bounded retries, or raises `EmbeddingError`.

**Architecture:** One module, `src/hrcheck/embedding.py`, outside the import-linter layers (ingestion and retriever both use it). A synchronous `httpx.Client` owned by `EmbeddingClient`; a retry loop per batch.

**Tech Stack:** Python 3.14, httpx, pydantic (`TypeAdapter` for the response), structlog, pytest with `httpx.MockTransport`.

**Spec:** `docs/superpowers/specs/2026-12-16-embedding-client-design.md`

## Global Constraints

- Retry only `httpx.TransportError` and HTTP 429, 500, 502, 503, 504; at most `EMBED_MAX_ATTEMPTS` tries; waits 1 s, 2 s, 4 s ...
- Every response is checked: one vector of `EMBEDDING_DIMENSIONS` numbers per text sent.
- Logs and error messages carry no text, vectors or TEI error message.
- Don't touch the splitter (2.3, in flight), `compose.yaml` or storage code.
- Context7 before using any library API not already in this plan.
- Review before commit: `clean-code-reviewer` on the uncommitted change, fix, then commit.
- Never merge the PR (CLAUDE.local.md). Stop once CI passes and report.

## Review Focus

1. A retry on an error that repeats (422) → `test_client_errors_fail_without_retry`.
2. Endless or unbounded retries → `test_gives_up_after_max_attempts`, `EMBED_MAX_ATTEMPTS` capped at 6.
3. Vectors out of order or of the wrong size reaching the database → `test_vectors_keep_input_order_across_batches`, `test_malformed_responses_are_rejected`.
4. Text in a log line → `test_logs_carry_no_text`.

---

### Task 1: Settings

**Files:** Modify `src/hrcheck/settings.py`, `.env.example`, `tests/test_settings.py`

- [ ] **Step 1:** Failing tests: defaults 8 / 120.0 / 3; zero batch size, zero timeout, 0 and 7 attempts fail.
- [ ] **Step 2:** Add `embed_batch_size`, `embed_timeout_seconds`, `embed_max_attempts`; list them in `.env.example`.

### Task 2: `EmbeddingClient`

**Files:** Create `src/hrcheck/embedding.py`, `tests/test_embedding.py`; modify `pyproject.toml`, `uv.lock` (`uv add httpx`).

**Interfaces:**
- Produces: `hrcheck.embedding.EmbeddingClient.from_settings(settings, transport=None)`, `.embed(texts) -> list[list[float]]`, `EmbeddingError(RuntimeError)`. Used by 2.6/2.7 (chunks) and 3.1 (questions).

- [ ] **Step 1:** Write the failing tests listed in the spec's "How it is checked".
- [ ] **Step 2:** `uv run pytest tests/test_embedding.py` → fails (`ModuleNotFoundError`).
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Tests pass; `make lint` passes.
- [ ] **Step 5:** Review (`clean-code-reviewer`), fix, commit `2.5: embedding client for the embed service`.

### Task 3: PR

- [ ] **Step 1:** `git push -u origin 2.5-embedding-client`; open PR titled `2.5 Embedding client`.
- [ ] **Step 2:** Wait for CI; report the link and status. Do not merge, do not tick PROGRESS.md (done after merge).
