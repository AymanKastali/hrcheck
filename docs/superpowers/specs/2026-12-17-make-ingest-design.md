# 2.8 `make ingest` and the end-to-end ingest test

Task 2.8 in [PROGRESS.md](../../../PROGRESS.md). Last slice of build step 2, Ingestion ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

2.7 built the worker and its `ingest_document` job, but nothing puts a file into the `uploads` volume or queues the job. Until the HR upload page (8.4) exists, an operator needs one command to load a policy document into a running stack. Nothing has yet checked that the whole chain works on the real services either: parsing in the worker container, the real `embed` service, and the real Postgres.

## Goal

- On the machine running the stack, `make ingest FILE=<document> METADATA=<metadata.json>` validates the input, stores the file in `uploads` under a new upload ID, queues `ingest_document`, prints the upload ID and returns. It exits non-zero with a one-line reason if anything is wrong, and leaves nothing behind in that case.
- An end-to-end test, run by hand against `make up`, queues the fixture handbook through `make ingest` and finds it stored with embedded chunks.

## Who uses it (owner's decisions)

- **An operator on the host running the stack**, through Compose. Nothing gets installed on the host, and Redis and the `uploads` volume stay unpublished.
- **Queue and return.** The result appears in the worker's logs (`ingest finished` or `ingest rejected` with the upload ID). No result backend, as in 2.7.
- **The end-to-end test runs by hand** against `make up`, not in CI: CI has no GPU, and each run would download about 2 GB of bge-m3.

## What gets built

### The queue command: `python -m hrcheck.worker.queue_ingest DOCUMENT METADATA`

It lives in `src/hrcheck/worker/` (the `(worker)` layer), since it imports the `ingest_document` task. It runs inside the shared app image, as the uid 1000 `app` user.

1. Read `Settings` and configure logging with `configure_logging`, like every other entry point.
2. **Validate the metadata first.** Read the JSON file and validate it with `DocumentMetadata.model_validate_json`. On failure, report the failing field locations only. That is the same message the task gives, so the formatting moves out of `tasks.py` into one shared function (for example in `hrcheck.document_metadata`), and both use it. No duplicated code.
3. **Check the document.** It must be a regular file of at most `parsing.MAX_FILE_BYTES` (the existing constant, not a copy). The format is not checked here: parsing detects it from the content, and a wrong format gets rejected by the worker with a logged reason.
4. **Store it.** Generate an upload ID with `uuid.uuid4().hex`, which matches the task's `UPLOAD_ID_PATTERN`. Copy the file into `uploads_dir` under a temporary name containing a `.`, which the pattern rejects, so the worker can never be pointed at a half-written file. Then rename it to the upload ID (`os.replace`, atomic on the same volume).
5. **Queue it** with `ingest_document.apply_async(args=(upload_id, metadata.model_dump(mode="json")))`, using a bounded publish retry (a few seconds in total). An unreachable Redis must fail the command, not hang it.
6. **If queuing fails,** delete the stored file and exit non-zero with "could not reach the job queue". No orphan upload stays behind.
7. **On success,** print `upload_id=<id> task_id=<celery task id>` as the first line on stdout, plus a line telling the operator how to follow it: `docker compose logs -f worker`, then look for those IDs. Every worker log line for the job already carries `task_id` (2.7 binds it), and so does Celery's own failure line. That makes the task ID the one key that finds every final outcome.

The exit code is 0 when queued and 1 on any rejection or failure. Each failure prints one line on stderr, with no traceback for expected failures (bad metadata, missing or oversized file, queue unreachable). Unexpected errors keep their traceback.

Logs: one `ingest queued` line with `upload_id`, `task_id`, `policy_name` and `version`. Never the document's contents. The host path is not logged either: inside the container it is always the fixed mount point below.

### `make ingest`

```make
ingest:  ## Queue a policy document for ingestion: make ingest FILE=leave.pdf METADATA=leave.json (stack must be up)
```

- Fails with a usage line if `FILE` or `METADATA` is missing.
- Runs `docker compose run --rm --no-deps` on the `worker` service, with the two host files bind-mounted read-only at fixed paths (for example `/ingest/document` and `/ingest/metadata.json`). The command is `python -m hrcheck.worker.queue_ingest /ingest/document /ingest/metadata.json`. The paths are absolute (`$(abspath ...)`) and quoted, so relative paths and spaces work.
- `--no-deps`: it does not start the stack. If the stack is down, step 5 fails with the "job queue" message. `make up` is the way to start it.
- Uses the existing `DOCKER_CONTEXT := default`. The host files must be readable by uid 1000; README says so.

### Metadata file (builder's call, see Decisions)

A JSON object with exactly `DocumentMetadata`'s fields:

```json
{
  "policy_name": "Employee handbook",
  "version": "2026-01",
  "effective_date": "2026-01-01",
  "country": "AE",
  "employee_groups": ["everyone"]
}
```

### End-to-end test

- `tests/e2e/test_ingest_end_to_end.py`, marked `e2e`. The marker is registered in `[tool.pytest]`, and `addopts` deselects it (`-m "not e2e"`), so `make test`, pre-commit and CI skip it.
- A new `make test-e2e` target runs `uv run pytest -m e2e`, with the stack already up.
- The test:
  1. Writes a metadata file for `tests/fixtures/handbook.pdf` with a policy name unique to the run (for example `E2E handbook <uuid>`), so it never replaces a real document.
  2. Runs `make ingest` and reads the upload ID and task ID from stdout's first line.
  3. **Waits for the job's final log line**, polling `docker compose logs worker` for a line carrying that task ID and one of: `ingest finished`, `ingest rejected`, `ingest timed out`, or Celery's failure line (`raised unexpected`). The first run downloads Docling's models into `worker-models`, so the wait is bounded at 45 minutes: the task's 30-minute hard limit plus its retry waits. A rejection or failure fails the test at once, with the logged reason.
  4. On `ingest finished`, asserts through `docker compose exec -T postgres psql` that the document with that policy name exists, has chunks, and has a chunk with the section path `3 Leave / 3.1 Annual leave` (the same expectation as 2.7's integration test). Embeddings are a non-null column, so every stored chunk has one.
  5. **Always cleans up** (in a fixture finalizer), and only once a final line has been seen, so the worker can never insert the document after cleanup: it deletes the document row (chunks go with it through `ON DELETE CASCADE`) and removes the uploaded file with `docker compose exec worker rm`. If no final line came within the bound, the finalizer deletes nothing. It fails with the policy name and task ID, so the operator can revoke the job or delete the row by hand, rather than racing a running job.
- If the stack is not up, it fails with a message telling the operator to run `make up`. It does not skip silently.

### Docs

- `README.md`: `make ingest` and `make test-e2e` in the command list, the metadata example, and the uid 1000 readability note.
- `PROGRESS.md`: tick 2.8 and add a log line once the PR is merged (the usual flow).

## How it is checked

- **Unit tests** for `queue_ingest` in `tests/worker/`, with `uploads_dir` set to a temporary directory (the existing autouse fixture) and `apply_async` replaced by a fake:
  - valid input: the file is copied byte for byte under a name that matches `UPLOAD_ID_PATTERN`, the job is queued with that ID and the metadata as JSON, the ID is printed, and the exit code is 0;
  - invalid metadata (bad JSON, a missing field, an unknown field, a bad country): exit 1, the message names the field, nothing is copied and nothing is queued;
  - a missing document, a directory, or a file over `MAX_FILE_BYTES`: exit 1, nothing copied, nothing queued;
  - queuing raises: exit 1, "could not reach the job queue", and `uploads_dir` is empty afterwards;
  - no temporary file is left in `uploads_dir` after either success or failure.
- **The shared metadata-error function** keeps the task's existing tests green. It gets its own test only if it gains behaviour.
- **Makefile:** a test that `make ingest` without `FILE` or `METADATA` fails with the usage line, without calling Docker.
- **End-to-end:** `make up`, then `make test-e2e` on the dev machine, passes. Record the run time in the PR.
- `make lint` passes.

## Non-goals

- Waiting for the job, or reporting its outcome from the command (owner's decision).
- Running the end-to-end test in CI (owner's decision).
- Queuing from the host without Docker, or publishing Redis or `uploads` to the host.
- Deleting uploads, or listing and removing ingested documents.
- Batch ingestion of a whole folder. Run the command once per file.
- Checking the file format before queuing: the worker already rejects it with a reason.
- Moving upload storage into a lower layer for the HR upload page (8.4). 8.4 moves it when it needs it.

## Anti-goals

- A half-copied file the worker could pick up.
- A stored file with no job, after queuing fails.
- A command that hangs when Redis is down.
- An end-to-end test that leaves its document or upload in the operator's database or volume.
- An end-to-end test that skips silently when the stack is down, and so looks green.
- Echoing metadata values or document contents into logs.

## Decisions (not made by the owner)

- **The metadata comes as a JSON file (`METADATA=`), not as one make variable per field.** The owner asked for best practice. A file is validated by `DocumentMetadata` directly, with no flag parsing or comma-splitting of employee groups. It has no shell-quoting trouble with names like `Leave & absence`. It can be kept in version control next to the document, so re-ingesting a version is the same command.
- **The command runs in a one-off `worker` container** (`docker compose run --rm --no-deps`): same image, same environment, and the `uploads` volume is already mounted.
- **It lives in the `(worker)` layer and queues with the imported task**, not `send_task` by name. It is part of the worker package, so the import is allowed and a typo in the task name cannot happen.
- **Upload ID `uuid4().hex`**: unguessable, carries no file name, and fits the task's pattern.
- **Temporary name plus atomic rename** for the copy. **Delete the file if queuing fails.**
- **The end-to-end test waits for the job's final log line, keyed by task ID, before asserting or cleaning up**, bounded at 45 minutes (30-minute hard limit plus retry waits). It does not revoke the job on timeout, and it does not clean up while the job may still be running. The reviewer pointed out that cleaning up early could let the worker insert the test document into the real database afterwards.
- **`make test-e2e`** as the documented way to run the end-to-end test.
