# 2.6 Chunk repository

Task 2.6 in [PROGRESS.md](../../../PROGRESS.md). Sixth slice of build step 2, Ingestion ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Ingestion ends with a document's sections (2.3) and their vectors (2.5) in memory. Search (3.1, 3.2) reads them from the `documents` and `chunks` tables (1.5). This task is the one write path between the two. Three things must hold:

- A document is never half-stored. An ingestion that fails partway must leave nothing new behind.
- Uploading the same policy version again (a fixed typo, re-tagged groups) replaces it: one row per `(policy_name, version)`, and no old chunks left over.
- Search never sees a gap. While a version is being replaced, readers see the old chunks until the new ones are committed.

## Goal

`save_document(session, metadata, sections, embeddings)` stores one policy version with its chunks in a single transaction, replacing any version stored under the same policy name and version, and returns the document's id.

## What gets built

- `src/hrcheck/storage/chunk_repository.py`:
  - `save_document(session: Session, metadata: DocumentMetadata, sections: Sequence[SectionToStore], embeddings: Sequence[list[float]]) -> int`.
  - `SectionToStore`, a `Protocol` with `section_path: Sequence[str]`, `page_start: int | None`, `page_end: int | None` and `text: str`. The splitter's `Section` (2.3) matches it as is. Storage sits below ingestion in the import-linter layers, so it cannot import `Section`.
- **Nullable pages.** `Chunk.page_start` and `Chunk.page_end` become `int | None`, with a new Alembic migration. DOCX sections have no pages (2.3), and a made-up page 1 would be a wrong citation. The `valid_page_range` check is replaced: either both pages are null, or `page_start >= 1 AND page_end >= page_start`. The current check passes when only one of them is null, because SQL treats a null check as passing.
- `tests/storage/conftest.py`: the Postgres testcontainer, `engine`, `connection` and `session` fixtures move here from `test_migrations.py` so both test files share one container per module.
- `tests/storage/test_chunk_repository.py`, plus extra page-range cases in `test_migrations.py`.

## Behaviour

- **One transaction.** `save_document` opens it with `session.begin()`. It commits on success and rolls back on any error, which is then re-raised. The session passed in must have no transaction open; SQLAlchemy raises otherwise. The caller (the Celery task in 2.7) creates the session; it never commits or rolls back.
- **Replace by upsert, not delete-then-insert:**
  1. `INSERT INTO documents ... ON CONFLICT (policy_name, version) DO UPDATE SET effective_date, country, employee_groups, ingested_at = now() RETURNING id`.
  2. `DELETE FROM chunks WHERE document_id = :id`.
  3. Insert the new chunks.

  The upsert locks the document row, so two workers saving the same version run one after the other: the second waits for the first to commit, then replaces its chunks. The last save wins, and nothing is duplicated. A delete-then-insert would let both workers find no row and then fail on the unique constraint. The document keeps its id across replacements; chunk ids change, and nothing stores them yet.
- **Mapping:**
  - `country` is stored as its two-letter code.
  - `employee_groups` is stored as a sorted list of enum values, so the same groups always produce the same row.
  - `position` is the section's index in `sections`, which is reading order.
  - `section_path` is converted to a `list`: psycopg writes lists as Postgres arrays, but not tuples, and `Section.section_path` is a tuple.
- **Checked before any SQL** (each raises `ValueError`, nothing is written):
  - `sections` is empty. A version with no chunks cannot be found by search, and replacing a good version with an empty one would lose it.
  - `sections` and `embeddings` have different lengths (`zip(strict=True)`).
- **Checked by the database:** a vector that is not 1024 numbers (`DataError`), and an invalid page range (`IntegrityError`). Both roll back the whole save.

## Logs and errors

- One `document saved` info line after the commit: `document_id`, `policy_name`, `version`, `chunk_count`. These are metadata, not policy content.
- No section text and no vectors in logs or error messages. The `ValueError` messages give counts only.
- Database errors propagate unchanged. The Celery task (2.7) decides whether to retry.

## How it is checked

Against a real pgvector Postgres through testcontainers (same image as `compose.yaml`), the way 1.5's tests already run:

- A save stores one document row with the metadata mapped as above, and the chunks in order, with section path, pages, text and vector.
- DOCX-style sections (both pages `None`) are stored.
- Saving the same name and version again leaves one document row, keeps its id, updates its metadata and `ingested_at`, and holds only the new chunks.
- A different version of the same policy is stored next to the old one.
- A wrong-length vector raises `DataError`, and the earlier version and its chunks are still there afterwards (rollback).
- Empty `sections` and mismatched lengths raise `ValueError` before any SQL runs; the session is left unused.
- A session with a transaction already open raises.
- Concurrent saves of the same version, using two real connections that commit: the second waits for the first, and the final state is one document holding only the second save's chunks. This test commits, so it cleans up its rows afterwards.
- The log line carries the counts and ids and no section text.
- Migrations: `alembic check` still matches the models; both pages null passes; only one null fails; the existing range cases still hold; upgrade and downgrade both run.

## Non-goals

- Building the engine or session factory, and the Celery task that calls this (2.7).
- Deleting a document or listing versions. Nobody asks for it yet; the HR upload page (8.4) may.
- Reading chunks back for search (3.1, 3.2) or by id (6.1 `get_section`).
- Choosing which version is current when several are stored. That is retrieval's job (3.x), using `effective_date`.
- Forbidden-content checks (2.4).

## Decisions (not made by the owner)

- **2.6 goes next**, ahead of 1.7 and 2.4: it is the next link in the ingestion chain, and everything it needs has landed.
- **A function, not a repository class.** There is one operation and no state to hold. Search queries (3.x) can sit next to it when they come.
- **`save_document` owns the transaction** (`session.begin()`), rather than leaving it to the caller. The single transaction is this task's promise, so it is kept in one place. If a future caller needs to combine it with other writes, this can change then.
- **The Protocol plus a parallel `embeddings` list**, rather than a new storage dataclass that 2.7 would fill field by field. `EmbeddingClient.embed` already returns vectors in input order; `zip(strict=True)` catches a mismatch.
- **Upsert with a row lock** to make concurrent replacement safe, rather than an advisory lock. It uses the unique constraint that is already there.
- **Empty `sections` is an error** rather than a no-op or a delete.
- **The document id stays stable** across replacements.
