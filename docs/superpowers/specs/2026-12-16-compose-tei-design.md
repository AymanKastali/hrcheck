# 1.3 Compose: `embed` and `rerank`

Task 1.3 in [PROGRESS.md](../../../PROGRESS.md). Third slice of build step 1 ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

Ingestion (2.5) turns every chunk into a `bge-m3` vector, and search (3.4) reranks the top 20 hits with `gte-reranker-modernbert-base`. Both models run on the CPU in Hugging Face's Text Embeddings Inference (TEI) server, one container per model, as STACK.md §4 locks. This task adds both to `compose.yaml` and makes sure each model is downloaded and loaded before anything depends on it.

## Goal

`docker compose up -d --wait` starts `embed` and `rerank` next to `postgres`, `redis` and `ollama`. On the first start each one downloads its model into the shared `hf-cache` volume, and reports `healthy` only once the model is loaded. Later starts reuse the cache.

## What gets built

Two new services and one named volume in `compose.yaml`. No Python code, no new files.

| Service | Image | Model (`--model-id`) | Memory limit | Health check | Volume |
| --- | --- | --- | --- | --- | --- |
| `embed` | `ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4` | `BAAI/bge-m3` | `2560m` | `curl -f http://localhost/health` | `hf-cache` → `/data` |
| `rerank` | same | `Alibaba-NLP/gte-reranker-modernbert-base` | `2560m` | same | same |

- **Image pinned to the patch release.** STACK.md §4 locks `cpu-1.9`, a moving tag that resolves to `cpu-1.9.4` today (image label `org.opencontainers.image.version`). Pinning `cpu-1.9.4` is the TEI pin from the STACK.md §7 week-1 checks.
- **Model as the container command, shared flags as environment:** `command: [--model-id, BAAI/bge-m3]`; `MAX_BATCH_TOKENS: 1024` and `TOKENIZATION_WORKERS: 2` in the shared `environment` (TEI reads each flag from an env var of the same name). The image's entrypoint is `text-embeddings-router`, so the server is PID 1 and gets `SIGTERM` from `docker stop`. Note: `command` replaces the image's default `--json-output`; keep it out, plain logs are easier to read by hand.
- **Shared model cache:** both services mount `hf-cache` at `/data`, the image's `HUGGINGFACE_HUB_CACHE`. Task 4.4 (HHEM in `api`) will reuse it.
- **Health = model loaded:** TEI only starts listening once the model is downloaded and loaded, so `curl -f http://localhost/health` failing means "not ready yet". `curl` ships in the image. `start_period: 30m` covers a first download of about 2.3 GB for `bge-m3` on a slow link. Later services use `depends_on: {embed: {condition: service_healthy}}`.
- **No `ports:`.** Other services reach them at `http://embed` and `http://rerank` (port 80) on the Compose network.
- Everything else (threads, dtype, truncation) stays at TEI's defaults.

## Revision after the first build attempt (2026-12-16)

With TEI defaults both containers were OOM-killed at `2g`. TEI warms up with a full batch of `--max-batch-tokens` (default 16384), which needs ~14 GB of RAM. Measured on the laptop:

- `bge-m3` with `--max-batch-tokens 1024 --tokenization-workers 2`: 1.9 GB. Kept.
- `bge-reranker-v2-m3`, same flags: 2.8 GB and **50 s** to rerank 20 sections of ~560 tokens, twice the whole 25 s per-question budget. Replaced by its STACK.md §6 fallback `Alibaba-NLP/gte-reranker-modernbert-base`: 1.1 GB, 9 s, ranks correctly.

The owner dropped the 5 s rerank threshold: speed is judged only against the 25 s per-question target. STACK.md, README and PROGRESS (2.3 section size) were updated to match. The table and bullets above already show the revised values; this supersedes the original model and "TEI defaults only" choices.

Fresh-cache rerun after the switch: both healthy with no OOM at `2g`, but `bge-m3` itself needs 1.9 GB, leaving ~110 MiB to spare (hitting the limit during the download is only page cache, which the kernel frees). Both limits raised to `2560m`; rerun from an empty cache passed. STACK.md §4 updated.

Consequence: inputs longer than 1024 tokens are cut (checked: a ~1,700-token input returns 200), so sections stay under ~900 tokens (task 2.3).

## How it is checked

- **Pre-commit / CI:** the existing `compose-config` hook validates `compose.yaml`. CI pulls no images; nothing new is needed.
- **By hand, before the PR** (plan Steps 4–8): fresh start is healthy; `/embed` returns a 1024-number vector; `/rerank` puts the relevant text first; rough timing of 20 sections through `/rerank`; `docker stats` memory for both; a restart without network still turns healthy; `docker compose stop` is well under 10 s; no published ports; memory limits `2684354560`. The automated smoke test is task 1.7.

## Non-goals

- Embedding and rerank clients (2.5, 3.4) and any `depends_on` wiring to these services.
- Model names in `.env.example` and the settings module (1.4).
- The real reranker timing on 20 policy sections (STACK.md §7). This task records a rough number on synthetic text only; the check stays open until the retrieval test on real sections (3.6).
- Switching `bge-m3` to its §6 fallback `gte-modernbert-base`.

## Anti-goals

- Any port published to the host.
- Any service, volume or image not in STACK.md §4. No GPU for TEI.
- Raising the memory limits or picking another image tag on your own. Stop and report.

## Calls made in this spec (not decided by the owner)

- Image `cpu-1.9.4` instead of the moving `cpu-1.9`.
- Default `--json-output` dropped by setting `command`.
- `start_period: 30m`, the same as `ollama`.
- Model IDs written once each in `command`, without a revision pin. If the offline restart check fails, stop and report; pinning `--revision` plus `HF_HUB_OFFLINE` is the likely fix, for the owner to approve.

## Left to the builder

Health check interval, timeout and retries (within the `start_period` above); a YAML anchor for the shared settings if it reads clearer; key order and comments in `compose.yaml`.
