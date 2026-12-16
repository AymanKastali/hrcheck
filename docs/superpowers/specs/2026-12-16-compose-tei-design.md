# 1.3 Compose: `embed` and `rerank`

Task 1.3 in [PROGRESS.md](../../../PROGRESS.md). Third slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Ingestion (2.5) turns every chunk into a `bge-m3` vector, and search (3.4) reranks the top 20 hits with `bge-reranker-v2-m3`. Both models run on the CPU in Hugging Face's Text Embeddings Inference (TEI) server, one container per model, as STACK.md §4 locks. This task adds both to `compose.yaml` and makes sure each model is downloaded and loaded before anything depends on it.

## Goal

`docker compose up -d --wait` starts `embed` and `rerank` next to `postgres`, `redis` and `ollama`. On the first start each one downloads its model into the shared `hf-cache` volume, and reports `healthy` only once the model is loaded. Later starts reuse the cache.

## What gets built

Two new services and one named volume in `compose.yaml`. No Python code, no new files.

| Service | Image | Model (`--model-id`) | Memory limit | Health check | Volume |
| --- | --- | --- | --- | --- | --- |
| `embed` | `ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4` | `BAAI/bge-m3` | `2g` | `curl -f http://localhost/health` | `hf-cache` → `/data` |
| `rerank` | same | `BAAI/bge-reranker-v2-m3` | `2g` | same | same |

- **Image pinned to the patch release.** STACK.md §4 locks `cpu-1.9`, a moving tag that resolves to `cpu-1.9.4` today (image label `org.opencontainers.image.version`). Pinning `cpu-1.9.4` is the TEI half of the week-1 check "pin the TEI and Langfuse image versions" (STACK.md §7).
- **Model as the container command:** `command: [--model-id, BAAI/bge-m3]`. The image's entrypoint is `text-embeddings-router`, so the server is PID 1 and gets `SIGTERM` from `docker stop`. Note: `command` replaces the image's default `--json-output`; keep it out, plain logs are easier to read by hand.
- **Shared model cache:** both services mount `hf-cache` at `/data`, the image's `HUGGINGFACE_HUB_CACHE`. Task 4.4 (HHEM in `api`) will reuse it.
- **Health = model loaded:** TEI only starts listening once the model is downloaded and loaded, so `curl -f http://localhost/health` failing means "not ready yet". `curl` ships in the image. `start_period: 30m` covers a first download of about 2.3 GB per model on a slow link. Later services use `depends_on: {embed: {condition: service_healthy}}`.
- **No `ports:`.** Other services reach them at `http://embed` and `http://rerank` (port 80) on the Compose network.
- Everything else stays at TEI's defaults (threads, batch sizes, truncation).

## Known risk: memory

`bge-m3` and `bge-reranker-v2-m3` each have about 568M parameters. TEI on CPU runs them in float32: about 2.3 GB of weights each, above the `2g` limit STACK.md §4 sets. The safetensors weights are memory-mapped, so the kernel may be able to page them, but it may also OOM-kill the container or make it very slow.

The builder measures, does not guess: if either container is OOM-killed or does not turn healthy within the limit, stop and report the `docker stats` / `docker inspect` numbers. Raising the limits is the week-1 check "measure real memory and tune the limits" (STACK.md §7) and is the owner's call.

## How it is checked

- **Pre-commit / CI:** the existing `compose-config` hook validates `compose.yaml`. CI pulls no images; nothing new is needed.
- **By hand, before the PR** (plan Steps 4–8): fresh start is healthy; `/embed` returns a 1024-number vector; `/rerank` puts the relevant text first; rough timing of 20 sections through `/rerank`; `docker stats` memory for both; a restart without network still turns healthy; `docker compose stop` is well under 10 s; no published ports; memory limits `2147483648`. The automated smoke test is task 1.7.

## Non-goals

- Embedding and rerank clients (2.5, 3.4) and any `depends_on` wiring to these services.
- Model names in `.env.example` and the settings module (1.4).
- The real reranker timing on 20 policy sections (STACK.md §7). This task records a rough number on synthetic text only; the check stays open until real sections exist (2.3).
- Switching to the §6 fallbacks (`gte-reranker-modernbert-base`, `gte-modernbert-base`).

## Anti-goals

- Any port published to the host.
- Any service, volume or image not in STACK.md §4. No GPU for TEI.
- Raising the memory limits or picking another image tag on your own. Stop and report.
- Tuning TEI flags (threads, batch sizes, `--dtype`) without a measured reason.

## Calls made in this spec (not decided by the owner)

- Image `cpu-1.9.4` instead of the moving `cpu-1.9`.
- Default `--json-output` dropped by setting `command`.
- `start_period: 30m`, the same as `ollama`.
- Model IDs written once each in `command`, without a revision pin. If the offline restart check fails, stop and report; pinning `--revision` plus `HF_HUB_OFFLINE` is the likely fix, for the owner to approve.

## Left to the builder

Health check interval, timeout and retries (within the `start_period` above); a YAML anchor for the shared settings if it reads clearer; key order and comments in `compose.yaml`.
