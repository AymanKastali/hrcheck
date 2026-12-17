# 1.7 `make up` / `make down` and the all-healthy smoke test

Task 1.7 in [PROGRESS.md](../../../PROGRESS.md). Last slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

The stack is seven Compose services (postgres, migrate, redis, ollama, embed, rerank, worker), but nothing starts them in one step or tells the operator whether they all came up. Today `docker compose up -d` returns as soon as containers start, even when a model download is still running or a service is crash-looping. Operators need one command that starts everything and fails loudly when any service is not healthy, and one that stops it without touching their data.

## Goal

- `make up` builds the app image, starts every service and returns only once each long-running service reports healthy and `migrate` has exited 0. It exits non-zero if any service turns unhealthy or `migrate` fails.
- `make down` stops and removes the containers and the network, and keeps every volume.

## What gets built

- **`Makefile`**:
  - `up`: `docker compose up --build --detach --wait`. `--wait` is the smoke test: Compose waits for every health check and for `migrate` to complete, and exits non-zero otherwise.
  - `down`: `docker compose down`, without `-v`, so the database, models and uploads survive.
  - Both run on the native Docker Engine through the existing `DOCKER_CONTEXT := default` export.
- **`compose.yaml`**: a health check on `worker`, the only long-running service without one: `celery inspect ping` to this worker's own node over Redis (`celery@$HOSTNAME`), interval 30 s, timeout 15 s, 3 retries, start period 2 min with 5 s start interval.
- **`README.md`**: `make up` / `make down` in the command list, with a note on the first-run download.

## How it is checked

- `tests/test_compose.py`: every service except the one-shot `migrate` (the only one with `restart: "no"`) defines a `healthcheck`. This keeps the `--wait` smoke test meaningful as services are added (api 4.7, ui 8.1, Langfuse 9.1).
- By hand, on the dev machine (RTX 4070, 8 GB): `make up` from empty volumes exits 0 and `docker compose ps -a` shows every service `healthy` and `migrate` `Exited (0)`. A second `make up` is quick and also exits 0. `make down` leaves `docker volume ls` unchanged.
- By hand: stopping `redis` turns `worker` unhealthy within its retry window.
- `make lint` passes.

## Non-goals

- Running the smoke test in CI: GitHub's runners have no GPU, and the first run downloads ~9 GB. It stays a manual check, like the week-1 checks in STACK.md §7.
- A `make clean` that deletes volumes. Deleting the database and models should be a deliberate `docker compose down -v`, not one make target away from `down`.
- Profiles or partial starts (`make up SERVICE=...`): plain `docker compose up <service>` already does that.

## Anti-goals

- `docker compose down -v` in `make down` (loses data).
- A shell loop that polls `docker compose ps`: `--wait` already does it.
- A worker health check that only checks the process is alive: it must prove the worker answers over the broker.

## Decisions

Made without the owner, production-safe defaults:

- No `--wait-timeout`. Every health check has a bounded `start_period` and `retries`, so a stuck service turns unhealthy and `--wait` fails on its own. A fixed timeout would have to cover the first ~9 GB download and would be wrong on any other connection.
- `--build` on `up`, so the containers never run an image older than the code.
- The worker pings its own node (`-d celery@$HOSTNAME`), so with more workers later each one reports only its own health.
