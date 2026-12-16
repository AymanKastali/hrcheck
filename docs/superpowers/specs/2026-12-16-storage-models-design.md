# 1.5 Storage models and Alembic

Task 1.5 in [PROGRESS.md](../../../PROGRESS.md). Fifth slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Ingestion (2.6) saves chunks with embeddings, and search (3.1, 3.2) reads them by vector and by keyword, filtered by the asker's country and employee group. Both need tables that exist, match the code, and can change later without hand-run SQL. This task defines those tables in SQLAlchemy 2.0 and creates them through an Alembic migration (STACK.md §5: "SQLAlchemy 2.0 + Alembic").

## Goal

`alembic upgrade head` against an empty pgvector Postgres creates the `documents` and `chunks` tables below, and `alembic check` then reports no difference between the models and the database.

## What gets built

- Dependencies (latest releases, `uv add`): `sqlalchemy`, `alembic`, `pgvector`, `psycopg[binary]`. Dev: `testcontainers[postgres]`.
- `src/hrcheck/storage/` (the bottom layer in import-linter):
  - `models.py`: `Base(DeclarativeBase)`, `Document`, `Chunk`, and `EMBEDDING_DIMENSIONS = 1024` (bge-m3's output size, STACK.md §5).
  - `database.py`: `database_url(settings: Settings) -> sqlalchemy.URL`, built with `URL.create("postgresql+psycopg", ...)` from the 1.4 fields, so the password is escaped correctly (the 1.4 spec handed this to 1.5).
  - `migrations/`: Alembic `env.py`, `script.py.mako`, and one revision `versions/…_documents_and_chunks.py`. `env.py` uses `Base.metadata` for autogenerate. It runs on a connection passed in through `config.attributes["connection"]` when one is given (Alembic's documented recipe for sharing a connection), and otherwise connects to `database_url(Settings.settings_cached())`. The tests use the first path to reach the throwaway container on its random port; the CLI and 1.6 use the second.
- `pyproject.toml`: a `[tool.alembic]` section with `script_location` pointing at `src/hrcheck/storage/migrations`, so there is no `alembic.ini` (Alembic ≥ 1.16 supports this). The migrations sit inside the package, so they ship in the image's installed package for 1.6.
- `tests/storage/test_migrations.py` (below).

### `documents`: one version of one policy

| Column | Type | Rule |
| --- | --- | --- |
| `id` | `bigint` identity | primary key |
| `policy_name` | `text` | not null |
| `version` | `text` | not null |
| `effective_date` | `date` | not null |
| `country` | `text` | not null; two-letter ISO code, validated before it gets here (2.1) |
| `employee_groups` | `text[]` | not null, at least one value (`CHECK cardinality(employee_groups) > 0`) |
| `ingested_at` | `timestamptz` | not null, default `now()` |

Unique `(policy_name, version)`: re-ingesting a version replaces it (2.6) instead of adding a duplicate.

### `chunks`: one section of a document

| Column | Type | Rule |
| --- | --- | --- |
| `id` | `bigint` identity | primary key; the chunk ID that answers cite (4.1) |
| `document_id` | `bigint` | not null, FK to `documents.id`, `ON DELETE CASCADE` |
| `position` | `integer` | not null; order within the document; unique with `document_id` |
| `section_path` | `text[]` | not null, e.g. `{"Leave", "Annual leave"}` |
| `page_start`, `page_end` | `integer` | not null; `CHECK page_start >= 1 AND page_end >= page_start` |
| `text` | `text` | not null |
| `embedding` | `vector(1024)` | not null |
| `search_vector` | `tsvector` | generated: `to_tsvector('english', text)` stored |

Indexes: HNSW on `embedding` with `vector_cosine_ops` (bge-m3 vectors are compared by cosine), GIN on `search_vector`, B-tree on `document_id`.

The migration runs `CREATE EXTENSION IF NOT EXISTS vector` first and its downgrade drops both tables (not the extension).

## How it is checked

`tests/storage/test_migrations.py`, against a throwaway Postgres started by testcontainers from the same image as `compose.yaml` (`pgvector/pgvector:1.0.0-pg18`), one container per test module:

- `upgrade head` then `check`: no drift between models and migration.
- Insert a document and a chunk through the ORM: the chunk reads back with its embedding, and `search_vector` matches a `plainto_tsquery('english', …)` on a word from its text.
- A second document with the same `policy_name` and `version` raises `IntegrityError`.
- Deleting a document deletes its chunks.
- `employee_groups = {}` and `page_end < page_start` each raise `IntegrityError`.
- `downgrade base` leaves neither table behind.
- `database_url` unit test (no container): the password with `@` and `/` round-trips and is hidden in `str(url)`.

`make lint` passes. CI runs the container tests (GitHub's Ubuntu runners have Docker).

## Non-goals

- Running migrations in Compose: that is 1.6 (`migrate` service). How the image finds the Alembic config without `pyproject.toml` (which the runtime image does not copy) is 1.6's call; keeping the migrations inside the package makes it a one-line `Config` there.
- Saving or querying chunks (2.6, 3.1, 3.2), an engine or session factory nobody uses yet.
- The Pydantic metadata model and the employee-group list (2.1). The database stores plain text; validation happens at upload.
- Tuning HNSW parameters (`m`, `ef_construction`): pgvector defaults until 3.6 measures retrieval.

## Anti-goals

- Copying document tags onto every chunk: they would go stale on re-ingest. Search joins `chunks` to `documents`.
- A schema change outside Alembic (`Base.metadata.create_all` in app code or tests).
- Tests that need the Compose stack running.

## Calls made in this spec (not decided by the owner)

- Tags on `documents`, not `chunks`, as discussed in chat; PROGRESS 1.5 wording "tag columns" refers to these.
- Integer identity keys, not UUIDs: single database, short IDs are easier for the LLM to copy into citations (4.1).
- `text[]` for employee groups, not a Postgres enum: adding a group then needs no migration, and 2.1 validates values.
- Generated `tsvector` column with the `english` config: v1 documents are English (STACK.md §1).
- testcontainers instead of a Postgres service in CI, so `make lint` runs the same tests locally and in CI.
- No `POSTGRES_PORT` setting: Compose always uses 5432 on its internal network, and the tests pass their connection to Alembic directly (above). `Settings` and `.env.example` stay unchanged.

## Left to the builder

Index and constraint names (use a SQLAlchemy naming convention on `Base.metadata`), revision file name, test fixture layout.
