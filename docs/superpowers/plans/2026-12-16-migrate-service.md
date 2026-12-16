# 1.6 `migrate` service Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `docker compose up migrate` runs `alembic upgrade head` once after `postgres` is healthy and exits 0, or non-zero on failure.

**Architecture:** A one-shot Compose service on the shared app image. The image gets `pyproject.toml` and Alembic finds the migrations as a package resource.

**Tech Stack:** Docker Compose on the native Docker Engine (`DOCKER_CONTEXT=default`), Alembic 1.20 with `[tool.alembic]`, testcontainers.

**Spec:** `docs/superpowers/specs/2026-12-16-migrate-service-design.md`

## Global Constraints

- No `ports:` on `migrate`. Memory limit via `deploy.resources.limits.memory`.
- No password in any test output, log line or committed file (other than the `.env.example` placeholder).
- Do not add api, worker or ui services.
- Review before commit: run the `clean-code-reviewer` agent on the uncommitted change, fix what it finds, then commit.

---

### Task 1: The `alembic` CLI works from the image's layout

**Files:**
- Create: `tests/storage/test_migrate_command.py`
- Modify: `pyproject.toml` (`[tool.alembic] script_location`), `Dockerfile` (copy `pyproject.toml`)

- [ ] **Step 1: Failing tests.** Run `alembic upgrade head` as a subprocess from a temp directory holding only a copy of `pyproject.toml`, env vars pointing at a testcontainers Postgres by its bridge IP: expect exit 0 and `alembic_version` at head. Second test: unreachable host, expect non-zero exit and no password in stdout/stderr.
- [ ] **Step 2: Run, see the first fail** with `Path doesn't exist: .../src/hrcheck/storage/migrations`.
- [ ] **Step 3: Fix.** `script_location = "hrcheck.storage:migrations"`; `COPY --from=builder /app/pyproject.toml ./` in the runtime stage.
- [ ] **Step 4: Run, see both pass.** `docker build -t hrcheck:dev . && docker run --rm hrcheck:dev alembic heads` prints the head revision.

### Task 2: `migrate` in `compose.yaml`

**Files:**
- Create: `tests/test_compose.py`
- Modify: `compose.yaml`

- [ ] **Step 1: Failing test** on `docker compose --env-file .env.example config --format json`: `migrate` command, `depends_on.postgres.condition == "service_healthy"`, `restart == "no"`, and no service has `ports`.
- [ ] **Step 2: Run, see it fail** (`KeyError: 'migrate'`).
- [ ] **Step 3: Add the service** per the spec.
- [ ] **Step 4: Run, see it pass.**

### Task 3: Real run, lint, review, PR

- [ ] **Step 1:** `cp -n .env.example .env; docker compose up migrate` (only postgres starts with it). Expect `exited with code 0`; run again, still 0. Then `POSTGRES_PASSWORD=wrong docker compose run --rm migrate`: non-zero. `docker compose down -v`.
- [ ] **Step 2:** `make lint` green.
- [ ] **Step 3:** `clean-code-reviewer` on the uncommitted change, fix, commit.
- [ ] **Step 4:** Tick 1.6 in `PROGRESS.md`, add the log line, push, open the PR `1.6 Migrate service`, add the PR number in a follow-up commit, wait for CI. Do not merge.
