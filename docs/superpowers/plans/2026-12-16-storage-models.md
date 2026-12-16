# 1.5 Storage models and Alembic Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `alembic upgrade head` on an empty pgvector Postgres creates `documents` and `chunks`, and `alembic check` reports no drift from the SQLAlchemy models.

**Architecture:** `src/hrcheck/storage/` holds the declarative models, a `database_url(settings)` helper and the Alembic environment with one hand-written revision. Alembic is configured from `[tool.alembic]` in `pyproject.toml`. Tests start a throwaway Postgres with testcontainers and hand its connection to Alembic through `config.attributes["connection"]`.

**Tech Stack:** Python 3.14, SQLAlchemy 2.0, Alembic ≥ 1.16, pgvector-python, psycopg 3, testcontainers[postgres], pytest.

**Spec:** `docs/superpowers/specs/2026-12-16-storage-models-design.md`

## Global Constraints

- Tables, columns, types and constraints exactly as in the spec tables; `EMBEDDING_DIMENSIONS = 1024`.
- Driver `postgresql+psycopg`; URL built with `sqlalchemy.URL.create`, never string formatting.
- No `alembic.ini`; config in `[tool.alembic]` with `script_location` under `src/hrcheck/storage/migrations`.
- Test image `pgvector/pgvector:1.0.0-pg18` (same as `compose.yaml`), one container per test module.
- No `Base.metadata.create_all` anywhere; schema only through the migration.
- No changes to `settings.py`, `.env.example` or `PROGRESS.md`.
- Context7 before using any library API not already in this plan.
- Review before commit: run the `clean-code-reviewer` agent on the uncommitted change, fix what it finds, then commit.
- Never merge the PR (CLAUDE.local.md). Stop once CI passes and report.

## Review Focus

1. An embedding of the wrong length (e.g. 768 numbers): Postgres must reject it, not store it → `test_wrong_embedding_length_is_rejected` in Task 2.
2. `alembic check` falsely reporting drift on the HNSW opclass index or the generated `tsvector` → `test_models_match_migration` in Task 2; fix with `include_object`/explicit index args, not by skipping the check.
3. Running `upgrade head` twice: second run is a no-op → `test_upgrade_is_idempotent` in Task 2.
4. A chunk pointing at a missing document → `IntegrityError` in `test_chunk_needs_existing_document` in Task 2.
5. A password containing `@`, `/` or `:` → `test_password_with_special_characters_round_trips` in Task 1.

---

### Task 1: Dependencies and `database_url`

**Files:**
- Modify: `pyproject.toml`, `uv.lock`
- Create: `src/hrcheck/storage/__init__.py`, `src/hrcheck/storage/database.py`
- Test: `tests/storage/test_database.py`

**Interfaces:**
- Consumes: `hrcheck.settings.Settings` (fields `postgres_host`, `postgres_user`, `postgres_db`, `postgres_password: SecretStr`).
- Produces: `hrcheck.storage.database.database_url(settings: Settings) -> sqlalchemy.URL`.

- [ ] **Step 1:** `uv add sqlalchemy alembic pgvector "psycopg[binary]"` and `uv add --dev "testcontainers[postgres]"`. Check `uv run alembic --version` ≥ 1.16.
- [ ] **Step 2: Write the failing tests.** Build `Settings` with `model_validate`-style keyword values (no environment): host `postgres`, user `hrcheck`, db `hrcheck`, password `p@ss/w:rd`, answer model `qwen3.5:9b`.
  - `test_url_uses_psycopg_driver`: `url.drivername == "postgresql+psycopg"`, `url.host == "postgres"`, `url.database == "hrcheck"`, `url.username == "hrcheck"`.
  - `test_password_with_special_characters_round_trips`: `url.password == "p@ss/w:rd"` and `make_url(url.render_as_string(hide_password=False)).password == "p@ss/w:rd"`.
  - `test_password_is_hidden_in_str`: `"p@ss" not in str(url)`.
- [ ] **Step 3:** `uv run pytest tests/storage/test_database.py -v` → fails (`ModuleNotFoundError`).
- [ ] **Step 4:** Implement `database_url` with `URL.create("postgresql+psycopg", username=..., password=settings.postgres_password.get_secret_value(), host=..., database=...)`.
- [ ] **Step 5:** Tests pass; `make lint` passes.
- [ ] **Step 6:** Review (`clean-code-reviewer`), fix, commit `1.5: add storage dependencies and database_url`.

### Task 2: Models, Alembic environment, first migration

**Files:**
- Create: `src/hrcheck/storage/models.py`, `src/hrcheck/storage/migrations/env.py`, `src/hrcheck/storage/migrations/script.py.mako`, `src/hrcheck/storage/migrations/versions/<rev>_documents_and_chunks.py`
- Modify: `pyproject.toml` (`[tool.alembic]`)
- Test: `tests/storage/test_migrations.py`

**Interfaces:**
- Consumes: `database_url` (Task 1), `Settings.settings_cached()`.
- Produces: `hrcheck.storage.models.Base`, `Document` (`id`, `policy_name`, `version`, `effective_date`, `country`, `employee_groups: list[str]`, `ingested_at`, `chunks` relationship), `Chunk` (`id`, `document_id`, `position`, `section_path: list[str]`, `page_start`, `page_end`, `text`, `embedding: list[float]`, `search_vector`), `EMBEDDING_DIMENSIONS`. Migration env contract: if `config.attributes.get("connection")` is set, run on it; else connect to `database_url(Settings.settings_cached())`.

- [ ] **Step 1: Write the failing tests.** Module-scoped fixture: `PostgresContainer("pgvector/pgvector:1.0.0-pg18", driver="psycopg")`, an engine on its URL, and a helper `alembic_config(connection) -> Config` that loads `[tool.alembic]` from `pyproject.toml` (`Config(toml_file=...)`) and sets `config.attributes["connection"]`. Upgrade to head once in the fixture; each test runs in a transaction rolled back afterwards.
  - `test_models_match_migration`: `command.check(config)` raises nothing.
  - `test_upgrade_is_idempotent`: `command.upgrade(config, "head")` again raises nothing.
  - `test_chunk_round_trips`: insert `Document(policy_name="Leave policy", version="v1", effective_date=date(2026, 1, 1), country="AE", employee_groups=["everyone"])` with one `Chunk(position=0, section_path=["Leave", "Annual leave"], page_start=3, page_end=4, text="Employees get 22 days of annual leave.", embedding=[0.1] * 1024)`; reading it back gives the same `section_path` and `len(embedding) == 1024`; `select(Chunk).where(Chunk.search_vector.op("@@")(func.plainto_tsquery("english", "annual leave")))` finds it.
  - `test_same_policy_version_twice_is_rejected`: second `Document` with same name and version → `IntegrityError`.
  - `test_deleting_document_deletes_chunks`: delete the document → `chunks` count 0.
  - `test_empty_employee_groups_is_rejected`: `employee_groups=[]` → `IntegrityError`.
  - `test_page_end_before_page_start_is_rejected`: `page_start=5, page_end=4` → `IntegrityError`.
  - `test_wrong_embedding_length_is_rejected`: `[0.1] * 768` → `DataError` or `StatementError` (whichever pgvector raises; assert on `sqlalchemy.exc.DBAPIError | StatementError`).
  - `test_chunk_needs_existing_document`: `Chunk(document_id=999_999, ...)` → `IntegrityError`.
  - `test_downgrade_removes_tables` (own container-level state: run last or in a separate fixture): `command.downgrade(config, "base")` → `inspect(engine).get_table_names()` has neither table; upgrade again afterwards.
- [ ] **Step 2:** `uv run pytest tests/storage/test_migrations.py -v` → fails (no models/config).
- [ ] **Step 3:** `models.py`: `Base(DeclarativeBase)` with `MetaData(naming_convention=...)` (ix, uq, ck, fk, pk). Columns per spec: `ARRAY(Text)` for `employee_groups` and `section_path`, `VECTOR(EMBEDDING_DIMENSIONS)` for `embedding`, `TSVECTOR` with `Computed("to_tsvector('english', text)", persisted=True)` for `search_vector`, `server_default=func.now()` for `ingested_at`, `ForeignKey(..., ondelete="CASCADE")`. Indexes: HNSW `postgresql_using="hnsw"`, `postgresql_ops={"embedding": "vector_cosine_ops"}`; GIN on `search_vector`; B-tree on `document_id`. Check constraints and unique constraints as in the spec. `Document.chunks` relationship with `passive_deletes=True`.
- [ ] **Step 4:** `[tool.alembic]` in `pyproject.toml`: `script_location = "%(here)s/src/hrcheck/storage/migrations"`. `env.py`: online mode only (offline raises a clear error), `target_metadata = Base.metadata`, the connection contract above. `script.py.mako` from Alembic's `generic` template.
- [ ] **Step 5:** Write the revision by hand: `op.execute("CREATE EXTENSION IF NOT EXISTS vector")`, then both tables and indexes matching the models; `downgrade` drops `chunks` then `documents`. Import `pgvector.sqlalchemy.VECTOR` in the revision.
- [ ] **Step 6:** `uv run pytest tests/storage -v` → all pass. If `check` reports drift, fix the model or revision until both agree.
- [ ] **Step 7:** `make lint` passes (ruff on migrations too; per-file ignores only if a rule fights Alembic's generated shape, e.g. `INP001` for `versions/`).
- [ ] **Step 8:** Review (`clean-code-reviewer`), fix, commit `1.5: add documents and chunks models with first migration`.

### Task 3: PR

- [ ] **Step 1:** Commit spec and plan if not already (`Add spec and plan for task 1.5`).
- [ ] **Step 2:** `git push -u origin 1.5-storage-models`; open PR titled `1.5 Storage models and Alembic` (no `PROGRESS.md` edit; it is ticked after merge).
- [ ] **Step 3:** Wait for CI; report the link and status. Do not merge.
