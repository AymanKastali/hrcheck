# 1.6 `migrate` service

Task 1.6 in [PROGRESS.md](../../../PROGRESS.md). Sixth slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

1.5 added the tables and an Alembic migration, but nothing runs it. The api (4.7) and worker (2.7) must never start against a database whose schema is older than their code. A one-shot Compose service that runs `alembic upgrade head` before them gives every `docker compose up` the current schema, with no hand-run step.

## Goal

`docker compose up migrate` waits for a healthy `postgres`, runs `alembic upgrade head` in the shared app image, and exits 0. A failed migration exits non-zero, so any service that depends on it with `condition: service_completed_successfully` does not start.

## What gets built

- **`compose.yaml`**: a `migrate` service.
  - `build: .` and `image: hrcheck:dev`, the same tag as `make image` and the pre-commit build, so later app services reuse the one image (STACK.md §4: one image, Compose sets the command).
  - `command: [alembic, upgrade, head]`.
  - `depends_on: {postgres: {condition: service_healthy}}`.
  - `restart: "no"`: it runs once per `up`; a failure stays failed and visible instead of looping.
  - `environment:` only what `Settings` needs, interpolated from `.env` with the same `:?` checks as `postgres`: `POSTGRES_USER`, `POSTGRES_DB`, `POSTGRES_PASSWORD`, `ANSWER_MODEL` (required by `Settings`), and `LOG_LEVEL` / `LOG_FORMAT` (empty when unset, which `Settings` treats as its default).
  - No `ports:`. Memory limit `256m` via `deploy.resources.limits.memory`, like the other services.
- **The image can find the migrations.** The runtime image holds only the virtualenv, so `alembic` there finds no config (checked: `FAILED: No 'script_location' key found in configuration.`). Two changes:
  - `[tool.alembic] script_location = "hrcheck.storage:migrations"`: Alembic's package-resource form. It resolves to the installed package in the image and to `src/` in the editable dev install.
  - The `Dockerfile` runtime stage copies `pyproject.toml` into `/app`, the working directory where the `alembic` CLI looks for it.

## How it is checked

- `tests/test_compose.py` (parses `docker compose --env-file .env.example config --format json`): `migrate` runs `alembic upgrade head`, waits for a healthy `postgres`, never restarts, and no service publishes a host port.
- `tests/storage/test_migrate_command.py` runs the real `alembic upgrade head` CLI, configured only through environment variables, as the container does:
  - from a directory holding only `pyproject.toml` (the image's layout) against a testcontainers Postgres: exits 0 and the schema is at head;
  - against an unreachable host: exits non-zero, and the password appears nowhere in the output.
- By hand: `docker compose up migrate` on an empty volume exits 0, a second run is a no-op that also exits 0, and a wrong password makes it exit non-zero.
- `make lint` passes.

## Non-goals

- Wiring `depends_on: migrate` into api, worker or ui: those services don't exist yet. Each adds `migrate: {condition: service_completed_successfully}` when it lands (2.7, 4.7, 8.1).
- `make up` / `make down` and the all-healthy smoke test (1.7).
- Docker secrets for the password: `postgres` already takes it from the environment; moving both is a separate change.

## Anti-goals

- Running migrations from app startup code (races between replicas).
- `restart: on-failure` (hides a broken migration behind retries).
- Logging the database URL or password.

## Decisions

Made without the owner, production-safe defaults:

- Image tag `hrcheck:dev`, shared with `make image`; a release tag is a deployment concern for later.
- Package-resource `script_location` plus copying `pyproject.toml` into the image, rather than copying the migration sources a second time into `/app/src`.
- `ANSWER_MODEL` is passed to `migrate` although it does not use it, because `Settings` requires it; making it optional would weaken the fail-fast check for the services that do.
- Memory limit `256m`: Alembic and SQLAlchemy stay well under 100 MB.
- `POSTGRES_HOST` is not passed: inside Compose the host is always the `postgres` service, the `Settings` default.
