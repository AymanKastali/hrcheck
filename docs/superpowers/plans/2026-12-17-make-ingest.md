# 2.8 `make ingest` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `make ingest FILE=... METADATA=...` stores a policy file in `uploads` and queues `ingest_document`; a by-hand end-to-end test proves the chain on the real stack.

**Architecture:** A small command module in the `(worker)` layer, run in a one-off `worker` container by `make ingest`. It validates the metadata, copies the file atomically under a `uuid4().hex` upload ID, and queues the imported task. The end-to-end test drives `make ingest` and reads Postgres through `docker compose exec`.

**Tech Stack:** Python 3.14, Celery 5 (`apply_async` with its default bounded publish retry, ~0.6 s), kombu, pydantic 2, pytest, Docker Compose on the native engine.

**Spec:** `docs/superpowers/specs/2026-12-17-make-ingest-design.md`

## Global Constraints

- No document contents and no metadata values in logs or error messages. Field locations only for invalid metadata.
- Nothing is left in `uploads_dir` after a failed run: no temporary file, no orphan upload.
- Expected failures print one line on stderr, exit code 1, no traceback. Success exits 0.
- Reuse `parsing.MAX_FILE_BYTES` and `tasks.UPLOAD_ID_PATTERN`; never copy their values.
- No `ports:` added to any service. Redis and `uploads` stay unpublished.
- The `e2e` marker is deselected by default, so `make test`, pre-commit and CI never run it.
- Review once per branch, before the PR: run the `clean-code-reviewer` agent on `main...HEAD`, then fix what it finds in new commits. Do not merge.

## Review Focus

- **Redis stopped while the stack is otherwise up:** the command must exit 1 within seconds with "could not reach the job queue", not hang (redis-py's connect can block on an unreachable host). Unit test in Task 2. Checked by hand in Task 4.
- **Host file not readable by uid 1000** (for example a `chmod 600` file owned by another user): exit 1 with a clear "cannot read" line, not a traceback. Unit test in Task 2 (an unreadable file).
- **Relative paths and spaces in `FILE`/`METADATA`:** must reach the container unchanged. Test in Task 3 (`make -n` output).
- **A symlink as `FILE`:** follow it (the bind mount already resolves it on the host). A directory is rejected. Unit test in Task 2 (directory).
- **The same metadata queued twice:** both runs get distinct upload IDs, and the second ingest replaces the first version (2.6 behaviour). Unit test in Task 2 (two calls, two different IDs).

---

### Task 1: One message for invalid metadata

**Files:**
- Modify: `src/hrcheck/document_metadata.py`, `src/hrcheck/worker/tasks.py` (`_validated_metadata`, `_field_location`)
- Test: `tests/worker/test_tasks.py` (existing tests must stay green)

**Interfaces:**
- Produces: `invalid_metadata_message(error: pydantic.ValidationError) -> str` in `hrcheck.document_metadata`. Returns `"invalid metadata: <loc>, <loc>"`, built from `error.errors(include_input=False, include_url=False)`, with `"(whole payload)"` for an empty location.

- [ ] **Step 1:** Move the message building out of `tasks._validated_metadata` and `tasks._field_location` into `invalid_metadata_message`. `_validated_metadata` keeps its `try`/`raise ValueError(invalid_metadata_message(error)) from None`.
- [ ] **Step 2:** `uv run pytest tests/worker/test_tasks.py tests/test_document_metadata.py`. Expected: all pass, including `test_invalid_metadata_values_stay_out_of_the_error_and_logs` (`"invalid metadata: country"`).
- [ ] **Step 3:** Commit: `Share the invalid-metadata message between task and producers`.

### Task 2: The queue command

**Files:**
- Create: `src/hrcheck/worker/queue_ingest.py`
- Test: `tests/worker/test_queue_ingest.py`

**Interfaces:**
- Consumes: `invalid_metadata_message` (Task 1), `DocumentMetadata`, `Settings.settings_cached()`, `configure_logging`, `tasks.ingest_document`, `tasks.UPLOAD_ID_PATTERN`, `parsing.MAX_FILE_BYTES`.
- Produces:
  - `class QueueIngestError(Exception)`: an expected failure. Its message is the stderr line.
  - `class QueuedIngest(NamedTuple)`: `upload_id: str`, `task_id: str`.
  - `queue_document(document: Path, metadata_file: Path) -> QueuedIngest`: raises `QueueIngestError` on an expected failure.
  - `main(argv: Sequence[str] | None = None) -> int`: argparse with positionals `document` and `metadata`. It configures logging, calls `queue_document`, prints `upload_id=<id> task_id=<id>` as stdout's first line plus the follow-up hint, and returns 0. On `QueueIngestError`, it prints the message on stderr and returns 1.
  - `if __name__ == "__main__": sys.exit(main())`. Run as `python -m hrcheck.worker.queue_ingest DOCUMENT METADATA`.

Tests use the autouse `uploads_dir` fixture from `tests/worker/conftest.py` and a `queued` fixture that monkeypatches `tasks.ingest_document.apply_async` with a recorder. Write the fixture `handbook.pdf` path and a valid metadata JSON (`LEAVE_METADATA`-style) into `tmp_path`.

- [ ] **Step 1: Failing tests.**
  - `test_valid_upload_is_stored_and_queued`: the exit code is 0. `uploads_dir` holds exactly one file, its name `UPLOAD_ID_PATTERN.fullmatch`es and its bytes equal the source. `apply_async` was called once with `args == (that_name, metadata.model_dump(mode="json"))`. Stdout's first line is `upload_id=<that_name> task_id=<the recorder's returned id>`, and stdout contains `docker compose logs -f worker`.
  - `test_each_run_gets_its_own_upload_id`: two calls of `queue_document` give two different upload IDs, and two files.
  - `test_invalid_metadata_is_rejected_before_storing` (parametrized: invalid JSON, a missing `version`, an unknown field `salary`, country `"XX"`): exit 1, stderr starts with `invalid metadata:`, the bad value `XX` is not in stderr, `uploads_dir` is empty, and nothing was queued.
  - `test_unusable_document_is_rejected_before_storing` (parametrized: missing path, a directory, an unreadable file `chmod 000` (skip if running as root), a sparse file of `MAX_FILE_BYTES + 1` bytes made with `truncate`): exit 1, one stderr line, `uploads_dir` empty, nothing queued.
  - `test_unreachable_queue_removes_the_stored_file`: `apply_async` raises `kombu.exceptions.OperationalError`. Exit 1, stderr is `could not reach the job queue`, `uploads_dir` is empty.
  - `test_unreachable_redis_fails_fast`: no fake. `REDIS_URL=redis://127.0.0.1:1/0` (nothing listens there), cache cleared. Exit 1 within 10 s (measure with `time.monotonic`), `uploads_dir` empty.
  - `test_queued_log_line_carries_ids_but_no_paths`: with `structlog.testing.capture_logs`, exactly one `ingest queued` event with `upload_id`, `task_id`, `policy_name` and `version`. The source path string appears in no event.
- [ ] **Step 2:** `uv run pytest tests/worker/test_queue_ingest.py`. Expected: fails on import (`queue_ingest` missing).
- [ ] **Step 3: Implement** `queue_ingest.py`, following the spec's numbered steps. Copy with `shutil.copyfile` to `uploads_dir / f"{upload_id}.partial"`, then `os.replace` to `uploads_dir / upload_id`. Unlink the temporary file in a `finally` if it still exists. Map `OSError` while reading or copying to `QueueIngestError("cannot read the document")` (or `"... metadata file"`), with no path in the message. `apply_async` keeps Celery's default `retry=True` policy, so do not pass a custom one. If `test_unreachable_redis_fails_fast` still exceeds 10 s, set `broker_connection_timeout` / `redis_socket_connect_timeout` in `celery_app.py` and record the value in the spec.
- [ ] **Step 4:** `uv run pytest tests/worker/`. Expected: all pass.
- [ ] **Step 5:** Commit: `Add the ingest queue command`.

### Task 3: `make ingest`, `make test-e2e`, the `e2e` marker, README

**Files:**
- Modify: `Makefile`, `pyproject.toml` (`[tool.pytest]`), `README.md`
- Test: `tests/test_makefile.py`

**Interfaces:**
- Consumes: `python -m hrcheck.worker.queue_ingest DOCUMENT METADATA` (Task 2).
- Produces: `make ingest FILE=<path> METADATA=<path>`, and `make test-e2e` (`uv run pytest -m e2e`). Task 4 calls `make ingest`.

- [ ] **Step 1: Failing tests.**
  - `test_ingest_without_arguments_prints_usage`: `make ingest` (and `make ingest FILE=x`) exits non-zero, and its stderr contains `usage: make ingest FILE=<document> METADATA=<metadata.json>`.
  - `test_ingest_mounts_both_files_read_only`: `make -n ingest FILE="my docs/leave.pdf" METADATA=meta.json`. The output contains `docker compose run --rm --no-deps`, `"<abs cwd>/my docs/leave.pdf":/ingest/document:ro`, `"<abs cwd>/meta.json":/ingest/metadata.json:ro`, `worker python -m hrcheck.worker.queue_ingest /ingest/document /ingest/metadata.json`.
- [ ] **Step 2:** `uv run pytest tests/test_makefile.py`. Expected: FAIL (no `ingest` target).
- [ ] **Step 3: Implement.** Add `ingest` and `test-e2e` to `.PHONY`, with `##` help comments. The usage check is a recipe line using `$(if $(and $(FILE),$(METADATA)),,$(error usage: ...))`, so Docker is never called. Mounts use `-v "$(abspath $(FILE))":/ingest/document:ro`.
- [ ] **Step 4:** `[tool.pytest]` gains `markers = ["e2e: needs the full stack from `make up`; run with `make test-e2e`"]` and `addopts = ["-m", "not e2e"]`. Check that `uv run pytest -m e2e` overrides it (the last `-m` wins).
- [ ] **Step 5:** README: `make ingest` and `make test-e2e` in the command list, the metadata JSON example from the spec, and the note "files must be readable by uid 1000 (the container's `app` user)".
- [ ] **Step 6:** `uv run pytest`. Expected: all pass, and no e2e tests are collected.
- [ ] **Step 7:** Commit: `Add make ingest and make test-e2e`.

### Task 4: End-to-end test on the real stack

**Files:**
- Create: `tests/e2e/test_ingest_end_to_end.py`

**Interfaces:**
- Consumes: `make ingest` (Task 3), and the Compose services `postgres` and `worker`.

- [ ] **Step 1: Write the test**, marked `pytest.mark.e2e`. Every `docker compose` call runs with `DOCKER_CONTEXT=default` from the repo root.
  - A module fixture checks `docker compose ps --status running --services` includes `postgres` and `worker`. Otherwise it calls `pytest.fail("stack not up: run make up first")`, never a skip.
  - A `handbook_ingest` fixture writes metadata for `tests/fixtures/handbook.pdf` with `policy_name = f"E2E handbook {uuid4().hex}"`, `version "2026-01"`, `effective_date 2026-01-01`, `country "AE"`, `employee_groups ["everyone"]`. It runs `make ingest` and parses `upload_id` and `task_id` from stdout's first line. The fixture yields them together with an `outcome` holder.
  - `wait_for_final_line(task_id) -> str`: polls `docker compose logs --no-log-prefix worker` every 10 s, for at most 45 min. It returns the first line that contains the task ID and one of `ingest finished`, `ingest rejected`, `ingest timed out`, `raised unexpected`. On timeout it returns `None`.
  - Finalizer: if the test never waited, it waits now. If a final line was seen, it runs `DELETE FROM documents WHERE policy_name = :name` (chunks cascade) and `docker compose exec -T worker rm -f /uploads/<id>`. If no final line came, it deletes nothing and calls `pytest.fail(f"job {task_id} still running; delete policy {name!r} by hand once it ends")`.
  - SQL runs through `docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -v ON_ERROR_STOP=1 -v policy=<name>'`, with the statement on stdin using `:'policy'`. The name is never formatted into the SQL.
  - `test_fixture_handbook_is_ingested_end_to_end`: `wait_for_final_line(task_id)` contains `ingest finished` (otherwise fail, showing the line). Then assert through psql: a `documents` row with that name exists, chunk count > 0, and a chunk with `section_path = ARRAY['3 Leave','3.1 Annual leave']` exists.
- [ ] **Step 2:** With no stack up, `make test-e2e` fails with `stack not up: run make up first`.
- [ ] **Step 3:** `make up`, then `make test-e2e`. Expected: PASS. Note the duration, both the first run (model download) and a second run.
- [ ] **Step 4:** After the run, the document is gone (`SELECT count(*) FROM documents WHERE policy_name LIKE 'E2E handbook %'` returns 0) and `/uploads` holds no leftover file from the test.
- [ ] **Step 5: By hand, Redis down:** `docker compose stop redis`, then `make ingest FILE=tests/fixtures/handbook.pdf METADATA=<file>` exits 1 within 10 s with `could not reach the job queue`, and `/uploads` gains no file. Then `docker compose start redis`.
- [ ] **Step 6:** Commit: `Add the end-to-end ingest test`.

### Task 5: Finish

- [ ] **Step 1:** `make lint` passes.
- [ ] **Step 2:** Branch review: the `clean-code-reviewer` agent on `main...HEAD`. Fix its findings in new commits.
- [ ] **Step 3:** Push, open the PR `2.8 make ingest` with the e2e durations from Task 4, wait for CI, and report the link and status. Do not merge.
- [ ] **Step 4:** After the owner merges: tick 2.8 in `PROGRESS.md` and add the log line (date, what landed, PR number, anything not yet checked by hand), in a `Record 2.8 in PROGRESS.md` PR, as with #18 and #20.
