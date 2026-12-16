# 2.6 Chunk repository Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `save_document(session, metadata, sections, embeddings)` stores one policy version with its chunks in a single transaction, replacing any version stored under the same policy name and version, and returns the document's id.

**Architecture:** One function in `src/hrcheck/storage/chunk_repository.py` (storage layer, so no import from `ingestion`; a `SectionToStore` Protocol stands in for `Section`). It owns the transaction (`session.begin()`), upserts the document row (which locks it), deletes its old chunks and inserts the new ones. A new Alembic migration makes the chunk page columns nullable.

**Tech Stack:** Python 3.14, SQLAlchemy 2 (`sqlalchemy.dialects.postgresql.insert`), psycopg, pgvector, Alembic, structlog, pytest + testcontainers (`pgvector/pgvector:1.0.0-pg18`).

**Spec:** `docs/superpowers/specs/2026-12-16-chunk-repository-design.md`

## Global Constraints

- Work on branch `2.6-chunk-repository` from `main`; commit the spec there with Task 1.
- Storage must not import `hrcheck.ingestion` (import-linter layers). `hrcheck.document_metadata` sits outside the layers and may be imported.
- No section text and no vectors in logs or error messages; `ValueError` messages give counts only.
- Database errors propagate unchanged (no wrapping, no retry).
- `save_document` never receives a session with a transaction already open; it does not swallow SQLAlchemy's error for that.
- Context7 before using any SQLAlchemy/Alembic API not already in the codebase (`postgresql.insert(...).on_conflict_do_update`, `alembic revision --autogenerate` output for check constraints).
- Review before commit: `clean-code-reviewer` on the uncommitted change, fix, then commit.
- Never merge the PR (CLAUDE.local.md). Stop once CI passes and report.

## Review Focus

1. A chunk with only one page null slipping past the check → `test_only_one_page_null_is_rejected` (Task 1).
2. A failed save leaving the earlier version damaged → `test_failed_save_keeps_previous_version` (Task 2).
3. Two workers saving the same version at once duplicating or mixing chunks → `test_concurrent_saves_of_same_version_last_wins` (Task 2).
4. Section text leaking into the log → `test_log_line_has_ids_and_counts_but_no_text` (Task 2).
5. Re-uploading with groups in another order producing a different row → `test_employee_groups_stored_sorted` (Task 2).

---

### Task 1: Shared test fixtures and nullable pages

**Files:**
- Create: `tests/storage/conftest.py`
- Create: `src/hrcheck/storage/migrations/versions/<rev>_nullable_chunk_pages.py` (via `uv run alembic revision --autogenerate -m "nullable chunk pages"`, then edited)
- Modify: `src/hrcheck/storage/models.py` (`Chunk.page_start`, `Chunk.page_end`, `valid_page_range`)
- Modify: `tests/storage/test_migrations.py`

**Interfaces:**
- Produces: fixtures in `tests/storage/conftest.py`: `engine` (module scope, migrated to head), `connection`, `session` (moved unchanged), and a new `alembic_config(connection) -> Config` fixture replacing the helper function (`tests/storage` is not on `pythonpath`, so test modules cannot import from conftest).
- Produces: `Chunk.page_start: Mapped[int | None]`, `Chunk.page_end: Mapped[int | None]`.

- [ ] **Step 1: Move fixtures.** Move `POSTGRES_IMAGE`, `PYPROJECT`, `engine`, `connection`, `session` into `tests/storage/conftest.py`. The helper becomes private `_alembic_config(connection)` there (the `engine` fixture uses it) plus an `alembic_config` fixture wrapping it; tests in `test_migrations.py` take `alembic_config: Config` instead of calling the helper. Run `uv run pytest tests/storage/test_migrations.py` → all pass.

- [ ] **Step 2: Write the failing tests** in `test_migrations.py`:

```python
def test_both_pages_null_is_accepted(session: Session) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=None, page_end=None)]))
    session.flush()


@pytest.mark.parametrize(("page_start", "page_end"), [(None, 4), (3, None)])
def test_only_one_page_null_is_rejected(session, page_start, page_end) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=page_start, page_end=page_end)]))
    with pytest.raises(IntegrityError):
        session.flush()


def test_page_zero_is_rejected(session: Session) -> None:  # page_start=0, page_end=0
    ...
```

Keep `test_page_end_before_page_start_is_rejected`, `test_models_match_migration`, `test_downgrade_removes_tables`. Add `test_downgrade_one_step_runs` (`command.downgrade(config, "-1")` then `upgrade(config, "head")`).

- [ ] **Step 3: Run** `uv run pytest tests/storage/test_migrations.py` → the null-page tests fail.

- [ ] **Step 4: Implement.** Models: both page columns `Mapped[int | None]`; constraint text, verbatim:

```
(page_start IS NULL AND page_end IS NULL) OR (page_start IS NOT NULL AND page_end IS NOT NULL AND page_start >= 1 AND page_end >= page_start)
```

Migration: `alter_column(..., nullable=True)` for both; drop `ck_chunks_valid_page_range` and create it with the new text (use `op.f("ck_chunks_valid_page_range")`, as the first migration does). Autogenerate does not detect check-constraint changes, so write those lines by hand. Downgrade restores the old constraint and `nullable=False` and deletes nothing: if DOCX chunks exist, Postgres refuses the `NOT NULL` and the downgrade fails rather than losing data. One-line comment saying so.

- [ ] **Step 5: Run** `uv run pytest tests/storage` → all pass; `make lint` passes.

- [ ] **Step 6: Review and commit.** `clean-code-reviewer` on the change, fix, then:
```bash
git add docs/superpowers/specs/2026-12-16-chunk-repository-design.md docs/superpowers/plans/2026-12-16-chunk-repository.md tests/storage src/hrcheck/storage
git commit -m "2.6: nullable chunk pages for DOCX sections"
```

### Task 2: `save_document`

**Files:**
- Create: `src/hrcheck/storage/chunk_repository.py`
- Create: `tests/storage/test_chunk_repository.py`

**Interfaces:**
- Consumes: `session` / `engine` fixtures (Task 1); `DocumentMetadata`, `EmployeeGroup` from `hrcheck.document_metadata`; `Document`, `Chunk`, `EMBEDDING_DIMENSIONS` from `hrcheck.storage.models`.
- Produces: `save_document(session: Session, metadata: DocumentMetadata, sections: Sequence[SectionToStore], embeddings: Sequence[list[float]]) -> int` and `class SectionToStore(Protocol)` with `section_path: Sequence[str]`, `page_start: int | None`, `page_end: int | None`, `text: str` (declare them as read-only properties so the frozen `Section` dataclass matches). Used by the Celery task in 2.7.

**Test fixture note:** the `session` fixture from Task 1 joins an outer transaction with `create_savepoint`, so `session.begin()` inside `save_document` becomes a savepoint and nothing is committed. Verify this with Context7 before relying on it. For the "transaction already open" test, use a plain `Session(bind=connection)` and call `session.begin()` first. The concurrency test uses `Session(engine)` sessions that really commit and deletes its rows in a `finally`.

Test helpers: `leave_policy_metadata(**overrides) -> DocumentMetadata` and a frozen dataclass `StoredSection` in the test file (do not import `hrcheck.ingestion.splitting.Section` there except in one test proving the real `Section` is accepted: `test_splitter_section_is_accepted`).

- [ ] **Step 1: Write the failing tests:**
  - `test_saves_document_and_chunks_in_order`: two sections; returns an int id; the `Document` row has `country == "AE"`, `employee_groups` as values, `effective_date`; chunks ordered by `position` are `0, 1` with matching `section_path` (list), pages, text and `len(embedding) == EMBEDDING_DIMENSIONS`.
  - `test_employee_groups_stored_sorted`: groups `{MANAGER, FULL_TIME}` → `["full_time", "manager"]`.
  - `test_sections_without_pages_are_stored`: both pages `None`.
  - `test_splitter_section_is_accepted`: `Section(("Leave",), None, None, "Leave\nbody")` saves.
  - `test_saving_same_version_replaces_it`: save 2 sections, then same name/version with new `effective_date`, `employee_groups` and 1 section → same id returned, one document row, its metadata updated, only the new chunk remains. (`now()` is constant inside the rolled-back test transaction, so `ingested_at` is asserted in the concurrency test, which commits.)
  - `test_other_version_is_stored_alongside`: `v1` and `v2` → two document rows, each with its own chunks.
  - `test_failed_save_keeps_previous_version`: save `v1`; save `v1` again with one 768-long vector → `DataError`; `v1` still has its original chunks and metadata.
  - `test_empty_sections_are_rejected` and `test_mismatched_lengths_are_rejected`: `ValueError`; message contains the counts and not the section text; `session.in_transaction()` is `False` afterwards (no SQL ran).
  - `test_open_transaction_is_rejected`: plain session with `begin()` already called → `sqlalchemy.exc.InvalidRequestError`.
  - `test_concurrent_saves_of_same_version_last_wins`: save `v1` with `Session(engine)` (commits) and read its `ingested_at`. Session A opens a transaction and locks that row (`select(Document).where(...).with_for_update()`), standing in for a worker mid-save. A `threading.Thread` runs `save_document(Session(engine), v1, new_sections, ...)`; after `thread.join(timeout=0.5)` assert `thread.is_alive()` (B waits on the lock). A commits; join B. Final state: one document row with the same id, only B's chunks, `ingested_at` later than the first save's. Delete the document in `finally`.
  - `test_log_line_has_ids_and_counts_but_no_text`: with `structlog.testing.capture_logs()`, one entry `{"event": "document saved", "document_id": id, "policy_name": ..., "version": ..., "chunk_count": 2, "log_level": "info"}`; no section text in `str(entries)`.

- [ ] **Step 2: Run** `uv run pytest tests/storage/test_chunk_repository.py` → fails (`ModuleNotFoundError`).

- [ ] **Step 3: Implement** in `chunk_repository.py`:
  - Validate first: `if not sections: raise ValueError("a document needs at least one section")`; length mismatch → `ValueError(f"got {len(sections)} sections but {len(embeddings)} embeddings")`. Then `zip(sections, embeddings, strict=True)` when building rows.
  - `with session.begin():` then
    1. `postgresql.insert(Document).values(...).on_conflict_do_update(index_elements=["policy_name", "version"], set_={effective_date, country, employee_groups, ingested_at: func.now()}).returning(Document.id)` → `document_id = session.scalar(...)`.
    2. `session.execute(delete(Chunk).where(Chunk.document_id == document_id))`.
    3. `session.execute(insert(Chunk), [ {document_id, position, section_path: list(...), page_start, page_end, text, embedding}, ... ])`.
  - Mapping: `country=str(metadata.country)`, `employee_groups=sorted(group.value for group in metadata.employee_groups)`, `position` = enumerate index.
  - After the `with` block: `logger.info("document saved", document_id=..., policy_name=..., version=..., chunk_count=len(sections))`; `logger = structlog.get_logger(__name__)` as in `embedding.py`.
  - Keep functions small: e.g. `_upsert_document(session, metadata) -> int`, `_replace_chunks(session, document_id, sections, embeddings) -> None`, `_check_inputs(sections, embeddings) -> None`.

- [ ] **Step 4: Run** `uv run pytest tests/storage` → all pass; `make lint` passes (import-linter included).

- [ ] **Step 5: Review and commit.** `clean-code-reviewer` on the change, fix, then:
```bash
git add src/hrcheck/storage/chunk_repository.py tests/storage/test_chunk_repository.py
git commit -m "2.6: save a document and its chunks in one transaction"
```

### Task 3: PR

- [ ] **Step 1:** `git push -u origin 2.6-chunk-repository`; open PR titled `2.6 Chunk repository`.
- [ ] **Step 2:** Wait for CI; report the link and status. Do not merge, do not tick PROGRESS.md (done after merge).
