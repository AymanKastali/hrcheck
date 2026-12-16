# 1.3 Compose: `embed` and `rerank` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `docker compose up -d --wait` starts `embed` (`BAAI/bge-m3`) and `rerank` (`Alibaba-NLP/gte-reranker-modernbert-base`) on the CPU with TEI. Each reports `healthy` only once its model is loaded. Neither publishes a host port.

**Architecture:** Two services and one named volume (`hf-cache`) added to the existing `compose.yaml`. The TEI router is the image entrypoint (PID 1); the model is passed as the command. The health check hits `/health`, which only answers once the model is loaded. No Python code; the existing `compose-config` pre-commit hook validates the file.

**Tech Stack:** Docker Compose v5 on the native Docker Engine (`DOCKER_CONTEXT=default`), `ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4`.

**Spec:** `docs/superpowers/specs/2026-12-16-compose-tei-design.md`

## Global Constraints

- Native Docker Engine only: run every `docker` command with `DOCKER_CONTEXT=default` (the Makefile exports it).
- Image exactly `ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4` for both. If the pull fails, stop and report; do not pick another tag.
- `embed`: `command: [--model-id, BAAI/bge-m3]`; `rerank`: `command: [--model-id, Alibaba-NLP/gte-reranker-modernbert-base]`; shared `environment: {MAX_BATCH_TOKENS: 1024, TOKENIZATION_WORKERS: 2}` (spec: Revision after the first build attempt).
- No `ports:`. No GPU reservation.
- `deploy.resources.limits.memory: 2560m` on each (raised from `2g` after the fresh-cache rerun). If a container is OOM-killed or never turns healthy, stop and report the numbers; do not raise the limit.
- Volume `hf-cache` mounted at `/data` on both.
- Health check `curl -f http://localhost/health`; `start_period: 30m`.
- Review before commit: run the `clean-code-reviewer` agent on the uncommitted change, fix what it finds, then commit.
- Never merge the PR (CLAUDE.local.md). Stop once CI passes and report.

## Review Focus

1. Memory: each model fits (or not) in `2560m`; OOM shows up as a restart loop, not as an error (Steps 4, 6).
2. Health means "model loaded", not just "process up" (Step 4: `--wait` returns only after the download).
3. Restart with no network still turns healthy from the cache (Step 7).
4. The reranker actually ranks: the relevant text comes first, not just a 200 (Step 5).
5. `docker stop` reaches the server: stop is fast, not a 10 s kill (Step 7).

---

### Task 1: `embed` and `rerank` services in `compose.yaml`

**Files:**
- Modify: `compose.yaml` (two services after `ollama`, `hf-cache` under `volumes:`)
- Modify: `STACK.md`, `README.md`, `PROGRESS.md` 2.3 (reranker switch and TEI settings, done during the revision)
- Modify: `PROGRESS.md` (tick 1.3 and add a log line, in the PR)

**Interfaces:**
- Consumes: nothing.
- Produces: `http://embed` (`POST /embed`, 1024-dim vectors) and `http://rerank` (`POST /rerank`) on the Compose network, ready once healthy; named volume `hf-cache` at `/data`. Tasks 2.5 and 3.4 call them; later services use `depends_on: {embed: {condition: service_healthy}}`.

- [ ] **Step 1: Branch from `main` and commit the spec and plan**

```bash
git switch main && git pull && git switch -c feat/1.3-compose-tei
git add docs/superpowers/specs/2026-12-16-compose-tei-design.md docs/superpowers/plans/2026-12-16-compose-tei.md
git commit -m "Add spec and plan for task 1.3"
```

- [ ] **Step 2: Pull the image first**

Run: `docker pull ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4`
Expected: pulls. If the tag doesn't exist, stop and report.

- [ ] **Step 3: Add the services**

Shape for `embed` (`rerank` is the same with its model ID; timings and comments are the builder's call within the constraints):

```yaml
  embed:
    image: ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4
    command: [--model-id, BAAI/bge-m3]
    environment:
      MAX_BATCH_TOKENS: 1024
      TOKENIZATION_WORKERS: 2
    volumes:
      - hf-cache:/data
    healthcheck:
      # TEI listens only once the model is loaded.
      test: [CMD, curl, -f, http://localhost/health]
      interval: 10s
      timeout: 5s
      retries: 3
      start_period: 30m  # covers a first ~2.3 GB download (bge-m3)
      start_interval: 5s
    deploy:
      resources:
        limits: { memory: 2560m }
```

and `hf-cache:` under `volumes:`.

Run: `uv run prek run compose-config --all-files`
Expected: `compose file is valid....Passed`

- [ ] **Step 4: Fresh start downloads, then is healthy, private and limited**

```bash
cp -n .env.example .env
docker compose rm -sfv embed rerank; docker volume rm hrcheck_hf-cache 2>/dev/null
docker compose up -d --wait
docker compose ps --format '{{.Service}} {{.Health}} {{.Ports}}'
for s in embed rerank; do docker inspect -f '{{.Name}} {{.HostConfig.Memory}} restarts={{.RestartCount}} oom={{.State.OOMKilled}}' $(docker compose ps -q $s); done
```

Expected: `up --wait` exits 0; all five services `healthy`; `embed` and `rerank` ports show only `80/tcp` with no `->`; memory `2684354560`, `restarts=0`, `oom=false`. If OOM or not healthy, stop and report (see Global Constraints). Leave `ollama-models` alone: no `down -v`.

- [ ] **Step 5: The models answer correctly**

```bash
docker compose exec embed curl -s localhost/embed -H 'Content-Type: application/json' \
  -d '{"inputs":"How many days of annual leave do I get?"}' | jq '.[0] | length'
docker compose exec rerank curl -s localhost/rerank -H 'Content-Type: application/json' \
  -d '{"query":"How many days of annual leave do I get?","texts":["Expenses must be filed within 30 days.","Employees receive 22 days of paid annual leave per year.","The office opens at 8 am."]}'
```

Expected: `1024`; the rerank result lists `"index":1` first with the highest score.

- [ ] **Step 6: Rough rerank timing and real memory**

```bash
body=$(uv run python -c 'import json; print(json.dumps({"query":"How many days of annual leave do I get?","texts":[("Section %d. " % i) + "Employees accrue paid leave monthly and must request it in advance. " * 40 for i in range(20)]}))')
docker compose exec rerank curl -s -o /dev/null -w '%{time_total}s\n' localhost/rerank -H 'Content-Type: application/json' -d "$body"
docker stats --no-stream --format '{{.Name}} {{.MemUsage}}' $(docker compose ps -q embed rerank)
```

Expected: a request time for 20 sections of ~560 tokens (record it; judged against the 25 s per-question budget, the real check on policy sections stays open until 3.6) and memory below the `2.5GiB` limit. Record both in the PR body.

- [ ] **Step 7: Offline restart from the cache; stop is clean**

```bash
for s in embed rerank; do
  c=$(docker compose ps -q $s)
  docker network disconnect hrcheck_default $c && docker restart $c
done
sleep 60; docker compose ps --format '{{.Service}} {{.Health}}' embed rerank
for s in embed rerank; do docker network connect hrcheck_default $(docker compose ps -q $s); done
time docker compose stop embed rerank
docker compose down
```

Expected: both `healthy` with no network (if not, wait up to the health retries; if still not, stop and report: pinning `--revision` + `HF_HUB_OFFLINE` is the owner's call); `stop` well under 10 s. `down` without `-v` keeps the downloads.

- [ ] **Step 8: Full checks**

Run: `make lint`
Expected: every hook passes, including `compose file is valid` and `check-yaml`.

- [ ] **Step 9: Review, then commit**

Dispatch the `clean-code-reviewer` agent on the uncommitted change; fix what it finds; rerun `make lint`. Then:

```bash
git add compose.yaml
git commit -m "Add embed and rerank TEI services (1.3)"
```

- [ ] **Step 10: PR, then stop**

Tick 1.3 in `PROGRESS.md` and add a log line. STACK.md §7 stays unticked (its TEI parts were reworded during the revision). Commit, push, and open a PR titled `1.3 Compose: embed and rerank` with the Step 5–7 results (rerank order, timing, `docker stats`, offline restart). Wait for CI to pass, then report the PR link and status. **Do not merge.**
