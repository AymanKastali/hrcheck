# 1.1 Compose: `postgres` and `redis`

Task 1.1 in [PROGRESS.md](../../../PROGRESS.md). First slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Every later task (migrations, ingestion, search, Celery, Langfuse) needs a database and a broker that start the same way on every run. This task gives them a `compose.yaml` the next tasks add services to.

## Goal

`docker compose up -d --wait` on the native Docker Engine starts `postgres` and `redis`, and both report `healthy`.

## What gets built

One new file, `compose.yaml`, at the repo root, plus a one-line `.env.example` and one pre-commit hook.

| Service | Image (locked in STACK.md §4) | Memory limit | Health check | Volume |
| --- | --- | --- | --- | --- |
| `postgres` | `pgvector/pgvector:1.0.0-pg18` | `1g` | `pg_isready -h 127.0.0.1 -U hrcheck -d hrcheck` | `pg-data` → `/var/lib/postgresql` |
| `redis` | `redis:8.6` | `512m` | `redis-cli ping` | none declared (the image's own `/data`, see below) |

- **Why `-h 127.0.0.1`:** on first start the image runs a temporary init server on the Unix socket only. A socket check can say `healthy` before the real server is up, and `--wait`, `migrate` (1.6) and the smoke test (1.7) would then race its restart.

- **No `ports:`** on either service. They are reachable only on the default Compose network (STACK.md §4: "everything else is reachable only on the internal Compose network").
- **Memory limits** via `deploy.resources.limits.memory`, the same form STACK.md §4 shows for `ollama`.
- **Postgres credentials:** `POSTGRES_USER=hrcheck` and `POSTGRES_DB=hrcheck` written in `compose.yaml`; `POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD in .env}` so Compose refuses to start without it. `.env` is already git-ignored and docker-ignored.
- **`.env.example`** with one line, `POSTGRES_PASSWORD=change-me`. Task 1.4 extends this file; it does not exist yet.
- **pgvector extension is not created here.** Creating it is a schema change and belongs to the Alembic migration in 1.5.
- **Postgres 18 volume path:** the pg18 images keep data under `/var/lib/postgresql/18/docker` and expect the volume on `/var/lib/postgresql`, not the older `/var/lib/postgresql/data`. Mount the parent.
- **Redis memory cap:** start Redis with `--maxmemory 400mb` (headroom under the 512 MB container limit). Redis's default eviction policy, `noeviction`, then returns an error when full instead of the kernel killing the container and dropping queued jobs. Do not change the policy: Celery must not lose tasks to eviction.

## How it is checked

- **Pre-commit / CI:** a new local hook in `.pre-commit-config.yaml`, `docker compose --env-file .env.example config --quiet`, on changes to `compose.yaml` or `.env.example`. It catches invalid Compose files in CI without starting containers (CI has no reason to pull images for this task).
- **By hand, before the PR:** `cp .env.example .env && docker compose up -d --wait`, then `docker compose ps` shows both services `healthy`, and `docker compose exec postgres psql -U hrcheck -c 'select 1'` works. `docker compose down` after. The automated smoke test is task 1.7.

## Non-goals

- `ollama`, `embed`, `rerank`, `migrate` and app services (1.2, 1.3, 1.6).
- `make up` / `make down` and the smoke test (1.7).
- Settings module and the full `.env.example` (1.4).
- Langfuse's database and sharing settings (9.1).
- Tuning Postgres (`shared_buffers` etc.): defaults fit a 1 GB limit; week-1 `docker stats` decides (STACK.md §7).

## Anti-goals

- Any port published to the host, even `127.0.0.1`.
- A password committed to the repo (other than the obvious placeholder in `.env.example`).
- Any extra volume, service or image not in STACK.md §4 (an image's own `VOLUME` does not count).
- Unverified image tags: the builder pulls `pgvector/pgvector:1.0.0-pg18` and `redis:8.6` first. If a tag does not exist, stop and report it; do not pick another (STACK.md §7 owns pinning).

## Calls made in this spec (not decided by the owner)

- Password from `.env` with a fail-fast `:?` check, user and database name fixed to `hrcheck`.
- No Redis volume declared in `compose.yaml` (STACK.md §4 lists none), and Redis's default persistence left as is. The `redis` image declares `VOLUME /data` itself, so Docker creates an anonymous volume and Redis writes its default RDB snapshots there. Compose keeps that volume when it recreates the container, so queued jobs survive `up`/recreate and are lost only on `docker compose down -v`. That is fine for a broker, and Langfuse (9.1) gets the same behaviour. Do not add `--save ""`: turning persistence off buys nothing.
- Redis `--maxmemory 400mb` with default `noeviction`.
- Compose validation hook in pre-commit (and so in CI); no container start in CI.

## Left to the builder

Health check intervals, retries and start periods; key order and formatting in `compose.yaml`; the hook's exact name.
