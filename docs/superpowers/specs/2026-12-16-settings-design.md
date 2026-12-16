# 1.4 Settings module

Task 1.4 in [PROGRESS.md](../../../PROGRESS.md). Fourth slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

From 1.5 on, Python code talks to the Compose services: SQLAlchemy and Alembic to `postgres`, Celery to `redis`, `ChatOllama` to `ollama`, the embedding and rerank clients to `embed` and `rerank`. Each needs an address, and `ChatOllama` needs the model name. This task gives them one typed, validated place to read those from the environment (twelve-factor config), so no module hard-codes a hostname or reads `os.environ` itself.

## Goal

`from hrcheck.settings import Settings` and `Settings.settings_cached()` return one validated, read-only settings object per process. A missing required variable or a malformed URL fails at startup with pydantic's error naming the field, not later on the first request.

## What gets built

- Dependency: `pydantic-settings` (latest release, which has `BaseSettings.settings_cached()`), added with `uv add`.
- `src/hrcheck/settings.py`: one `Settings(BaseSettings)` class, `frozen=True`, no env prefix (so `POSTGRES_PASSWORD` is the same variable Compose already uses), environment variables only (no `env_file`).
- `.env.example`: every variable below, with the Compose default as its value and a one-line comment for each group.
- `compose.yaml`: every value the app shares with a container comes from `.env`, never hard-coded twice. `ollama` reads `ANSWER_MODEL` (`${ANSWER_MODEL:?set ANSWER_MODEL in .env}`); `postgres` reads `POSTGRES_USER` and `POSTGRES_DB` the same way, in its `environment` and its `pg_isready` health check. So the database the app logs into and the model it asks for are always the ones Compose created.
- `tests/test_settings.py`: unit tests (below).
- README: one line on configuration pointing at `.env.example`, if it has a setup section that lists `.env`.

### Fields

| Env variable | Type | Default | Used by |
| --- | --- | --- | --- |
| `POSTGRES_HOST` | `str` | `postgres` | 1.5 |
| `POSTGRES_USER` | `str` | required | 1.5, and `postgres` in Compose |
| `POSTGRES_DB` | `str` | required | 1.5, and `postgres` in Compose |
| `POSTGRES_PASSWORD` | `SecretStr` | required | 1.5 |
| `REDIS_URL` | `RedisDsn` | `redis://redis:6379/0` | 2.7 |
| `OLLAMA_URL` | `HttpUrl` | `http://ollama:11434` | 4.2 |
| `ANSWER_MODEL` | `str` | required | 4.2, and `ollama` in Compose |
| `EMBED_URL` | `HttpUrl` | `http://embed` | 2.5 |
| `RERANK_URL` | `HttpUrl` | `http://rerank` | 3.4 |

Defaults are the Compose service names. Values Compose also reads are required and have no default, in Python or in Compose: one copy in `.env`, and a missing one fails instead of silently drifting apart. `.env.example` sets them to `hrcheck`, `hrcheck` and `qwen3.5:9b`, the values in use today, so the existing `pg-data` volume keeps working.

## How it is checked

- `tests/test_settings.py` (pytest `monkeypatch` for the environment; call `Settings()` directly, not the cached one):
  - with only the required variables set, every default matches the table (`HttpUrl` normalises `http://embed` to `http://embed/`; compare accordingly);
  - a missing `POSTGRES_PASSWORD` raises `ValidationError`;
  - a malformed `EMBED_URL` raises `ValidationError`;
  - the password does not appear in `repr(settings)`;
  - assigning to a field raises (frozen).
- `make lint` passes (ruff, ty, import-linter, pytest, image build, `compose-config` with `.env.example`).
- By hand: `docker compose up -d --wait postgres ollama` still turns healthy with the values coming from `.env`, on the existing volumes.

## Non-goals

- The SQLAlchemy database URL. Task 1.5 builds it from these fields with `sqlalchemy.URL.create(...)`, which escapes the password correctly and keeps the driver choice in 1.5.
- Wiring settings into any service, `env_file` entries in Compose (1.6, 2.7, 4.7 add the app services). Failing at startup is each entry point's job: its first line calls `Settings.settings_cached()`. The module docstring states this rule; those tasks apply it.
- Settings for later parts: eval grader model (5.3), HHEM revision (4.4), Langfuse (9.x).

## Anti-goals

- Reading `os.environ` anywhere else in `src/`.
- A secret's value in logs, `repr` or error messages.
- A module-level `settings = Settings()`: importing `hrcheck.settings` must not need the environment.

## Calls made in this spec (not decided by the owner)

- **Limits are not in this task.** PROGRESS 1.4 says "limits"; top 20 → keep 6 (3.4), ~900-token sections (2.3) and 4 LLM calls per question (6.2) are tuned by evals, not changed per deployment, and no code uses them yet. Each lands as a named constant in the module that uses it, in its own task. Putting them in settings now would be unused config. PROGRESS 1.4 text is edited to "service URLs and model name".
- **Embed and rerank model names are not settings.** Each TEI container serves exactly one model fixed in `compose.yaml`; clients never send a model name.
- Postgres as separate fields, not one `DATABASE_URL`, so `POSTGRES_PASSWORD` stays the single copy of the password that Compose already reads.
- `settings_cached()` from pydantic-settings instead of a hand-written `functools.cache` wrapper.
- Module at `src/hrcheck/settings.py`, outside the import-linter layers, since every layer may read it.
- `ANSWER_MODEL`, `POSTGRES_USER` and `POSTGRES_DB` moved to `.env` for Compose too (above). The local, untracked `.env` gets those three lines added.
- If ty rejects `Settings()` without its required arguments, a targeted `# ty: ignore[...]` on that call in the tests, not a global rule change.

## Left to the builder

Test names and layout, comment wording in `.env.example`, field order.
