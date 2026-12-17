# 1.7 `make up` / `make down` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `make up` starts every service and fails unless all are healthy; `make down` stops them and keeps the volumes.

**Architecture:** `docker compose up --wait` is the smoke test. Every long-running service carries a health check, which a compose test enforces.

**Tech Stack:** Docker Compose v5 on the native Docker Engine (`DOCKER_CONTEXT=default`), Celery 5 `inspect ping`.

**Spec:** `docs/superpowers/specs/2026-12-17-make-up-down-design.md`

## Global Constraints

- No `ports:` on any service. No `-v` on `down`.
- No password in any test output, log line or committed file (other than the `.env.example` placeholder).
- Review once per branch, before the PR: run the `clean-code-reviewer` agent on `main...HEAD`, then fix what it finds in new commits.

---

### Task 1: Every long-running service reports its health

**Files:**
- Modify: `tests/test_compose.py`, `compose.yaml` (`worker.healthcheck`)

- [ ] **Step 1: Failing test.** `test_every_long_running_service_reports_its_health`: the services with `restart: "no"` are exactly `{"migrate"}`, and every other service has a `healthcheck`.
- [ ] **Step 2: Run, see it fail** on `worker`.
- [ ] **Step 3: Fix.** `worker.healthcheck`: `celery -A hrcheck.worker.celery_app inspect ping -d "celery@$$HOSTNAME" -t 5`, interval 30s, timeout 15s, retries 3, start_period 2m, start_interval 5s.
- [ ] **Step 4: Run, see it pass.**

### Task 2: `make up` and `make down`

**Files:**
- Modify: `Makefile`, `README.md`

- [ ] **Step 1:** `up: docker compose up --build --detach --wait`; `down: docker compose down`; both in `.PHONY` with `##` help comments.
- [ ] **Step 2:** README command list gains `make up` (first run pulls ~9 GB) and `make down` (keeps volumes).

### Task 3: Smoke test by hand

- [ ] **Step 1:** `make up` from empty volumes exits 0; `docker compose ps -a` shows every service `healthy` and `migrate` `Exited (0)`.
- [ ] **Step 2:** `docker compose stop redis`; within ~2 min `worker` shows `unhealthy`. `docker compose start redis`; it turns `healthy` again.
- [ ] **Step 3:** A second `make up` exits 0. `make down`, then `docker volume ls` still lists all five hrcheck volumes.
- [ ] **Step 4:** If the worker health check's peak memory or duration is out of line (`docker stats`, health log), adjust and record it in the spec.

### Task 4: Finish

- [ ] **Step 1:** `make lint` passes.
- [ ] **Step 2:** Tick 1.7 in `PROGRESS.md` and add the log line (PR number once known).
- [ ] **Step 3:** Branch review (`clean-code-reviewer` on `main...HEAD`), fix findings, push, open the PR, wait for CI, report. Do not merge.
