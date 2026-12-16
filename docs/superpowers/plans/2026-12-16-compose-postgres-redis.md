# 1.1 Compose: `postgres` and `redis` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `docker compose up -d --wait` starts `postgres` and `redis`, both `healthy`, with no host ports.

**Architecture:** One `compose.yaml` at the repo root, a one-line `.env.example`, and a pre-commit hook that validates the Compose file (CI runs every pre-commit hook via `make lint`). No Python code.

**Tech Stack:** Docker Compose v5 on the native Docker Engine (`DOCKER_CONTEXT=default`), `pgvector/pgvector:1.0.0-pg18`, `redis:8.6`, prek.

**Spec:** `docs/superpowers/specs/2026-12-16-compose-postgres-redis-design.md`

## Global Constraints

- Native Docker Engine only: run every `docker` command with `DOCKER_CONTEXT=default` (the Makefile exports it).
- Images exactly `pgvector/pgvector:1.0.0-pg18` and `redis:8.6`. If a pull fails, stop and report; do not pick another tag.
- No `ports:` on any service.
- Memory limits via `deploy.resources.limits.memory`: `postgres` `1g`, `redis` `512m`.
- Postgres: `POSTGRES_USER: hrcheck`, `POSTGRES_DB: hrcheck`, `POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}`.
- Postgres volume `pg-data` mounted at `/var/lib/postgresql` (not `/var/lib/postgresql/data`).
- Postgres health check `pg_isready -h 127.0.0.1 -U hrcheck -d hrcheck`.
- Redis command `redis-server --maxmemory 400mb`; eviction policy left at its default. Health check `redis-cli ping`. No Redis volume in `compose.yaml`.
- No extra services, volumes or images. No `CREATE EXTENSION vector` (that's task 1.5).
- Review before commit: run the `clean-code-reviewer` agent on the uncommitted change, fix what it finds, then commit.

## Review Focus

1. Missing `.env` → `docker compose` refuses to start with "set POSTGRES_PASSWORD in .env" (Task 1, Step 6).
2. First start on an empty volume → `--wait` returns only once the real server accepts TCP connections, not the init server (Task 1, Step 7).
3. `down` then `up` without `-v` → Postgres data is still there, which proves the volume path is right (Task 1, Step 8).
4. Nothing published to the host → `docker compose ps` shows no published ports (Task 1, Step 7).
5. Limits actually applied → container memory is 1 GiB / 512 MiB and Redis `maxmemory` is `419430400` (Task 1, Step 7).

---

### Task 1: `compose.yaml` with `postgres` and `redis`, validated in pre-commit

**Files:**
- Modify: `.pre-commit-config.yaml` (append to the `local` repo, after `docker-build`)
- Create: `compose.yaml`
- Create: `.env.example`
- Modify: `PROGRESS.md` (only if it exists on the branch: tick 1.1 and add a log line after merge)

**Interfaces:**
- Consumes: nothing.
- Produces: services `postgres` (host `postgres`, port 5432, user/db `hrcheck`, password from `POSTGRES_PASSWORD`) and `redis` (host `redis`, port 6379), named volume `pg-data`, and `.env.example` that later tasks (1.4) extend. Later services use `depends_on: {postgres: {condition: service_healthy}}`.

- [ ] **Step 1: Branch from `main`**

```bash
git switch main && git pull && git switch -c feat/1.1-compose-postgres-redis
```

- [ ] **Step 2: Add the failing check — the Compose validation hook**

Append to the `local` repo in `.pre-commit-config.yaml`:

```yaml
      - id: compose-config
        name: compose file is valid
        entry: env DOCKER_CONTEXT=default docker compose --env-file .env.example config --quiet
        language: system
        files: ^(compose\.yaml|\.env\.example)$
        pass_filenames: false
```

- [ ] **Step 3: Run it to see it fail**

Run: `uv run prek run compose-config --all-files`
Expected: hook is skipped (no matching files). Then run the entry directly: `docker compose --env-file .env.example config --quiet`
Expected: FAIL, no configuration file / `.env.example` not found.

- [ ] **Step 4: Create `.env.example` and `compose.yaml`**

`.env.example` is exactly `POSTGRES_PASSWORD=change-me`. `compose.yaml` holds the two services and the `pg-data` volume with the values in Global Constraints; health check intervals and retries are the builder's call.

- [ ] **Step 5: Run the hook to see it pass**

Run: `uv run prek run compose-config --all-files`
Expected: `compose file is valid....Passed`

- [ ] **Step 6: Missing password is refused**

Run: `docker compose --env-file /dev/null config --quiet`
Expected: non-zero exit, error contains `set POSTGRES_PASSWORD in .env`.

- [ ] **Step 7: Fresh start is healthy, private and limited**

```bash
cp -n .env.example .env
docker compose down -v
docker compose pull            # stop and report if a tag doesn't exist
docker compose up -d --wait
docker compose ps --format '{{.Service}} {{.Health}} {{.Ports}}'
docker compose exec postgres psql -h 127.0.0.1 -U hrcheck -d hrcheck -c 'select 1'
docker compose exec redis redis-cli config get maxmemory
docker inspect -f '{{.Name}} {{.HostConfig.Memory}}' $(docker compose ps -q)
```

Expected: `up --wait` exits 0; both services `healthy`, ports show only `5432/tcp` / `6379/tcp` with no `->` (nothing published to the host); `select 1` returns one row; `maxmemory` is `419430400`; memory is `1073741824` for postgres and `536870912` for redis.

- [ ] **Step 8: Data survives a restart**

```bash
docker compose exec postgres psql -h 127.0.0.1 -U hrcheck -d hrcheck -c 'create table persist_check (id int)'
docker compose down && docker compose up -d --wait
docker compose exec postgres psql -h 127.0.0.1 -U hrcheck -d hrcheck -c 'drop table persist_check'
docker compose down -v
```

Expected: `DROP TABLE` succeeds (the table survived `down`/`up`).

- [ ] **Step 9: Full checks**

Run: `make lint`
Expected: every hook passes, including `compose file is valid` and `check-yaml`.

- [ ] **Step 10: Review, then commit**

Dispatch the `clean-code-reviewer` agent on the uncommitted change; fix what it finds; rerun `make lint`. Then:

```bash
git add compose.yaml .env.example .pre-commit-config.yaml
git commit -m "Add compose.yaml with postgres and redis (1.1)"
```

- [ ] **Step 11: PR**

Push, open a PR titled `1.1 Compose: postgres and redis`, wait for CI, merge, then tick 1.1 in `PROGRESS.md` with a log line (in the PR itself if `PROGRESS.md` is already on `main`).
