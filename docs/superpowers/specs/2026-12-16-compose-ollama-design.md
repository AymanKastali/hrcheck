# 1.2 Compose: `ollama`

Task 1.2 in [PROGRESS.md](../../../PROGRESS.md). Second slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

The answer call (4.2), the agent (6.x) and the eval grader (5.3) all talk to one Ollama server on the GPU. This task adds it to `compose.yaml` with the settings STACK.md §4 locks, and makes sure the answer model is on disk before anything depends on it.

## Goal

`docker compose up -d --wait` starts `ollama` next to `postgres` and `redis`. On the first start it pulls `qwen3.5:9b`, and only then reports `healthy`. Later starts reuse the downloaded model and need no network.

## What gets built

One new service and one named volume in `compose.yaml`. No Python code, no new files.

| Service | Image (locked in STACK.md §4) | Memory limit | Health check | Volume |
| --- | --- | --- | --- | --- |
| `ollama` | `ollama/ollama:0.40.22` | `4g` | `ollama show "$ANSWER_MODEL"` (server up **and** model present) | `ollama-models` → `/root/.ollama` |

- **GPU:** `deploy.resources.reservations.devices: [{ driver: nvidia, count: 1, capabilities: [gpu] }]`, exactly as in STACK.md §4. The host already has the NVIDIA runtime and CDI specs (`docker info` lists `nvidia` and `nvidia.com/gpu=all`).
- **Ollama settings**, as environment variables in `compose.yaml`, copied from STACK.md §4:
  `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=5m`, `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`.
- **Context window:** `OLLAMA_CONTEXT_LENGTH=8192`. STACK.md §4 gives the answer LLM an 8k context. Ollama's default on an 8 GB GPU is 4k, so any request without `num_ctx` would silently get half the window.
- **Model name in one place:** `ANSWER_MODEL: qwen3.5:9b` in the service's environment. The startup script and the health check both read it, so the §6 fallback (`qwen3:8b`) is a one-line change. Ollama ignores the variable.
- **Pull on first start:** the entrypoint runs `ollama serve` as the main process (`exec`, so it is PID 1 and gets `SIGTERM` from `docker stop`). A background step waits until the server answers, then runs `ollama pull "$ANSWER_MODEL"` only if `ollama show` says it is missing. That skip means an offline restart works.
- **Health = model ready:** because the health check is `ollama show "$ANSWER_MODEL"`, later services can use `depends_on: {ollama: {condition: service_healthy}}` and know the model is there. `start_period` must cover a first pull of about 6.6 GB on a slow link (30 min or more). If the pull fails, the check keeps failing, the service turns `unhealthy`, `--wait` fails and the logs show the pull error.
- **No `ports:`.** Other services reach it at `http://ollama:11434` on the Compose network. The image already sets `OLLAMA_HOST=0.0.0.0:11434` inside the container.

## How it is checked

- **Pre-commit / CI:** the existing `compose-config` hook validates `compose.yaml`. CI has no GPU and pulls no images; nothing new is needed.
- **By hand, before the PR** (plan Steps 4–8): fresh start is healthy and pulls the model; settings appear in the server's startup log; one prompt runs with `ollama ps` showing `100% GPU` and context `8192`; a restart pulls nothing; `docker compose stop ollama` finishes well under Docker's 10 s timeout; no published ports; memory limit `4294967296`. The automated smoke test is task 1.7.

## Non-goals

- `gemma3:4b`, the eval grader: pulled by the `evals` task (5.3), not on every start.
- `embed`, `rerank` (1.3), `migrate` (1.6), app services and `depends_on` wiring to `ollama` (they don't exist yet).
- Settings module and model names in `.env.example` (1.4). `ANSWER_MODEL` stays in `compose.yaml` until then.
- The week-1 hallucination and refusal measurement (STACK.md §7). This task records only whether the model fits 100% on the GPU.

## Anti-goals

- Any port published to the host, even `127.0.0.1`.
- Any service, volume or image not in STACK.md §4. In particular, no separate one-shot "pull" container.
- Unverified image tag: the builder pulls `ollama/ollama:0.40.22` first. If it does not exist, stop and report; do not pick another.
- Switching to the §6 fallback on your own. If `ollama ps` shows less than `100% GPU`, stop and report the split; the owner decides.
- Pulling the model again on every start (slow, and it breaks offline restarts).

## Calls made in this spec (not decided by the owner)

- `OLLAMA_CONTEXT_LENGTH=8192` as a server default (STACK.md gives 8k but lists no setting for it).
- `OLLAMA_NO_CLOUD=1`: turns off Ollama's cloud models and web search, so HR questions cannot leave the laptop through a model name typo or a cloud tag. One line, no cost locally.
- Model name in a service-level `ANSWER_MODEL` variable rather than written twice.
- Pull in the background inside the `ollama` container, health check gated on the model, instead of a one-shot pull service.
- If the pull fails, the container keeps running (unhealthy) instead of exiting, so `docker compose logs ollama` still shows why.

## Left to the builder

Health check interval, timeout and retries (within the `start_period` constraint above); the exact wording of the startup script; key order and comments in `compose.yaml`.
