# 1.2 Compose: `ollama` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `docker compose up -d --wait` starts `ollama` on the GPU with the STACK.md §4 settings. It reports `healthy` only once `qwen3.5:9b` is on disk, and it publishes no host ports.

**Architecture:** One service and one named volume added to the existing `compose.yaml`. The entrypoint runs the server as PID 1 and pulls the model in the background if it is missing. The health check asks for the model. No Python code; the existing `compose-config` pre-commit hook validates the file.

**Tech Stack:** Docker Compose v5 on the native Docker Engine (`DOCKER_CONTEXT=default`) with the NVIDIA runtime, `ollama/ollama:0.40.22`, `qwen3.5:9b`.

**Spec:** `docs/superpowers/specs/2026-12-16-compose-ollama-design.md`

## Global Constraints

- Native Docker Engine only: run every `docker` command with `DOCKER_CONTEXT=default` (the Makefile exports it).
- Image exactly `ollama/ollama:0.40.22`. If the pull fails, stop and report; do not pick another tag.
- No `ports:`.
- `deploy.resources.limits.memory: 4g`; `deploy.resources.reservations.devices: [{ driver: nvidia, count: 1, capabilities: [gpu] }]`.
- Volume `ollama-models` mounted at `/root/.ollama`.
- Environment: `ANSWER_MODEL: qwen3.5:9b`, `OLLAMA_MAX_LOADED_MODELS: 1`, `OLLAMA_NUM_PARALLEL: 1`, `OLLAMA_KEEP_ALIVE: 5m`, `OLLAMA_FLASH_ATTENTION: 1`, `OLLAMA_KV_CACHE_TYPE: q8_0`, `OLLAMA_CONTEXT_LENGTH: 8192`, `OLLAMA_NO_CLOUD: 1`.
- `ollama serve` is `exec`'d (PID 1). The pull runs in the background and only when `ollama show "$ANSWER_MODEL"` fails.
- Health check `ollama show "$ANSWER_MODEL"`; `start_period` ≥ 30 min.
- If the model does not run at `100% GPU`, stop and report. Do not switch to `qwen3:8b`.
- Review before commit: run the `clean-code-reviewer` agent on the uncommitted change, fix what it finds, then commit.

## Review Focus

1. First start on an empty volume → `--wait` returns only after the model is pulled (Step 4).
2. Settings actually reach the server, not just the container env (Step 5).
3. Model fits fully on the GPU with an 8k context (Step 6).
4. Restart pulls nothing and still turns healthy (Step 7).
5. `docker stop` reaches the server: stop is fast, not a 10 s kill (Step 7).
6. Nothing published to the host; memory limit applied (Step 4).

---

### Task 1: `ollama` service in `compose.yaml`

**Files:**
- Modify: `compose.yaml` (new service after `redis`, `ollama-models` under `volumes:`)
- Modify: `PROGRESS.md` (tick 1.2 and add a log line, in the PR)

**Interfaces:**
- Consumes: nothing.
- Produces: service `ollama` at `http://ollama:11434` on the Compose network, with `qwen3.5:9b` ready once healthy; named volume `ollama-models`. Later services use `depends_on: {ollama: {condition: service_healthy}}`. Task 1.4 may lift `ANSWER_MODEL` into `.env.example`.

- [ ] **Step 1: Branch from `main`**

```bash
git switch main && git pull && git switch -c feat/1.2-compose-ollama
```

- [ ] **Step 2: Pull the image first**

Run: `docker pull ollama/ollama:0.40.22`
Expected: pulls. If the tag doesn't exist, stop and report.

- [ ] **Step 3: Add the service**

Add to `compose.yaml` (comments and health check timings are the builder's call, within the constraints):

```yaml
  ollama:
    image: ollama/ollama:0.40.22
    environment:
      ANSWER_MODEL: qwen3.5:9b  # read by the startup script and health check, ignored by Ollama
      OLLAMA_MAX_LOADED_MODELS: 1
      OLLAMA_NUM_PARALLEL: 1
      OLLAMA_KEEP_ALIVE: 5m
      OLLAMA_FLASH_ATTENTION: 1
      OLLAMA_KV_CACHE_TYPE: q8_0
      OLLAMA_CONTEXT_LENGTH: 8192
      OLLAMA_NO_CLOUD: 1
    # Pull the answer model in the background on first start; the server stays PID 1 so it gets SIGTERM.
    entrypoint:
      - /bin/sh
      - -c
      - |
        (until ollama list > /dev/null 2>&1; do sleep 1; done
         ollama show "$$ANSWER_MODEL" > /dev/null 2>&1 || ollama pull "$$ANSWER_MODEL") &
        exec ollama serve
    volumes:
      - ollama-models:/root/.ollama
    healthcheck:
      # Healthy only once the model is on disk, so dependants never wait on a pull.
      test: [CMD-SHELL, 'ollama show "$$ANSWER_MODEL" > /dev/null']
      interval: 10s
      timeout: 5s
      retries: 3
      start_period: 30m
      start_interval: 5s
    deploy:
      resources:
        limits: { memory: 4g }
        reservations:
          devices: [{ driver: nvidia, count: 1, capabilities: [gpu] }]
```

and `ollama-models:` under `volumes:`.

Run: `uv run prek run compose-config --all-files`
Expected: `compose file is valid....Passed`

- [ ] **Step 4: Fresh start pulls, then is healthy, private and limited**

```bash
cp -n .env.example .env
docker compose down -v
docker compose up -d --wait          # first run downloads ~6.6 GB
docker compose ps --format '{{.Service}} {{.Health}} {{.Ports}}'
docker compose logs ollama | grep -i pulling | head -3
docker inspect -f '{{.Name}} {{.HostConfig.Memory}}' $(docker compose ps -q ollama)
```

Expected: `up --wait` exits 0; all three services `healthy`; `ollama` ports show only `11434/tcp` with no `->`; logs show the pull; memory `4294967296`.

- [ ] **Step 5: Settings reach the server**

Run: `docker compose logs ollama | grep 'server config'`
Expected: the config line shows `OLLAMA_MAX_LOADED_MODELS:1`, `OLLAMA_NUM_PARALLEL:1`, `OLLAMA_KEEP_ALIVE:5m0s`, `OLLAMA_FLASH_ATTENTION:true`, `OLLAMA_KV_CACHE_TYPE:q8_0`, `OLLAMA_CONTEXT_LENGTH:8192`, `OLLAMA_NO_CLOUD:true` (exact formatting may differ). The log also names the RTX 4070 as the inference compute device.

- [ ] **Step 6: Model runs fully on the GPU**

```bash
docker compose exec ollama ollama run qwen3.5:9b 'Reply with the word ok.'
docker compose exec ollama ollama ps
```

Expected: a reply; `ollama ps` shows `100% GPU` and context `8192`. Record the `ollama ps` line in the PR body. If it shows a CPU/GPU split, stop and report (STACK.md §6 fallback is the owner's call).

- [ ] **Step 7: Restart pulls nothing; stop is clean**

```bash
time docker compose stop ollama
docker compose down && docker compose up -d --wait
docker compose logs ollama | grep -ci pulling
docker compose down
```

Expected: `stop` takes well under 10 s; second `up --wait` turns healthy in seconds; the pull count is `0`. Leave the volume in place (`down` without `-v`) to keep the 6.6 GB download.

- [ ] **Step 8: Full checks**

Run: `make lint`
Expected: every hook passes, including `compose file is valid` and `check-yaml`.

- [ ] **Step 9: Review, then commit**

Dispatch the `clean-code-reviewer` agent on the uncommitted change; fix what it finds; rerun `make lint`. Then:

```bash
git add compose.yaml
git commit -m "Add ollama service with GPU and first-start model pull (1.2)"
```

- [ ] **Step 10: PR**

Tick 1.2 in `PROGRESS.md` and add a log line, commit, push, and open a PR titled `1.2 Compose: ollama` with the `ollama ps` output from Step 6. Wait for CI, merge on GitHub, switch to `main` and pull, then delete the branch locally and on the remote.
