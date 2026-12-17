# 2.7 Celery app and `ingest_document` task

Task 2.7 in [PROGRESS.md](../../../PROGRESS.md). Seventh slice of build step 2, Ingestion ([STACK.md §8](../../../STACK.md#8-build-order)).

## Why

The ingestion pieces exist but nothing runs them together: parsing (2.2), section splitting (2.3), embeddings (2.5) and the chunk repository (2.6). Parsing a handbook takes seconds to minutes on the CPU, and embedding it can wait out a restarting `embed` service, so this cannot happen inside an HTTP request. STACK.md puts it in a Celery `worker` on Redis. This task builds that worker and the one job it runs. 2.8 (`make ingest`) and the HR upload page (8.4) only queue the job.

## Goal

A queued `ingest_document` job turns one uploaded policy file into a stored document version with embedded chunks, or fails with a clear, logged reason. It retries only failures that can pass on their own.

## What gets built

- `src/hrcheck/worker/` (the `(worker)` layer already in the import-linter contract):
  - `celery_app.py`: the Celery app. The broker is `Settings.redis_url`. It configures logging and validates `Settings` when the worker process starts, not on import.
  - `tasks.py`: the `ingest_document` task.
- `Settings.uploads_dir: Path`, default `/uploads`: where uploaded files live, named by upload ID.
- `EmbeddingUnavailableError(EmbeddingError)` in `hrcheck.embedding`. It is raised when the client runs out of retries on transient failures. Permanent failures stay a plain `EmbeddingError`: a 4xx, a wrong vector size, a bad URL.
- `Dockerfile`: create `/uploads` and `/home/app/.cache/huggingface` owned by `app` before `USER app`. A named volume mounted on an existing directory takes that directory's owner. Otherwise it would be root-owned, and the worker, which runs as uid 1000, could not write to it.
- `celery` added to the dependencies (with the `redis` extra).
- `compose.yaml`: the `worker` service and the `uploads` volume.
- Tests in `tests/worker/`, plus a new case in `tests/test_compose.py`.

## The task

`ingest_document(upload_id: str, metadata: dict) -> int`, which returns the document id.

- **Arguments are JSON** (Celery's default serializer). `metadata` is `DocumentMetadata.model_dump(mode="json")` and the task validates it back with `DocumentMetadata.model_validate`. A queued job carries no pickled objects.
- **`upload_id`** names the file `uploads_dir / upload_id`. It is checked before use: only letters, digits, `-` and `_` (an upload ID is generated, never an uploader's file name). This stops path traversal such as `../etc/passwd`, and keeps file names that could identify a person out of Docling's logs (see `parsing.py`).
- **Steps:** `parse_document` → *forbidden-content guard (2.4)* → `split_into_sections` → `EmbeddingClient.embed` on the section texts → `save_document` in a fresh session. `EmbeddingClient` is used as a context manager. The engine is built once per worker process from `database_url(settings)`.
- **The uploaded file is kept** after success: jump-to-citation (8.3) opens it. Deleting uploads is not part of this task.

### 2.4 runs in parallel

2.4 adds `reject_forbidden_content(document: DoclingDocument) -> None` in `hrcheck.ingestion.content_guard`. It raises `ForbiddenContentError(ValueError)`. The call goes between parsing and splitting, so a rejected file is never embedded or stored. **Whichever PR merges second adds that call** and the test for it, so neither branch waits for the other.

## Failures

| Failure | Behaviour |
|---|---|
| Invalid `upload_id`, invalid `metadata`, missing file | Fail at once, no retry. |
| `DocumentParsingError`, `ForbiddenContentError` (both `ValueError`), empty sections (`ValueError` from `save_document`) | Fail at once, no retry. Retrying would give the same result. |
| `EmbeddingUnavailableError` | Retry. The client has already retried its own transient errors for up to ~6 minutes, so this covers longer outages, such as the embed container restarting or still downloading its model. |
| Other `EmbeddingError` (4xx, wrong vector size) | Fail at once, no retry. It would fail the same way again. |
| `sqlalchemy.exc.OperationalError` (Postgres down or restarting) | Retry. |
| Anything else | Fail, no retry, and the error is logged with a traceback. |

- **Retries:** at most 3, with exponential backoff of 60, 120 and 240 s. Celery's jitter picks a random wait up to each of those, which spreads retries out after an outage. After the last one, the job fails.
- **Re-running is safe:** `save_document` replaces the same `(policy_name, version)`, so a retry, or a job run twice after a worker crash, leaves one copy.
- **Acknowledged late:** a job is acknowledged only after it finishes (`acks_late`). Each worker process takes one job at a time (`prefetch_multiplier=1`).
- **No poison loop:** `reject_on_worker_lost` stays off. Suppose a file gets the worker's child process killed (OOM on a hostile 500-page file). The job is then marked failed rather than requeued, so it cannot kill the worker over and over and block all ingestion. The failure is logged, and HR can upload the file again.
- **Time limits:** soft 25 minutes, which raises inside the task and logs `ingest timed out`, and hard 30 minutes, which kills the child. The broker's `visibility_timeout` is 2 hours, above the hard limit, so a long job is never handed to a second worker while it is still running.
- **Fixed task name `hrcheck.ingest_document`:** this is the public contract. Producers that may not import `hrcheck.worker` (8.4's `ui` is a sibling layer) queue by name with `send_task`. 2.8 decides where its producer lives.
- **No result backend:** nothing reads results yet (`ignore_result`). A status table for the UI is not part of this task (owner's decision).

## Logs

- `ingest started` and `ingest finished` (with `upload_id`, `policy_name`, `version`, `document_id`, `section_count`, duration) and `ingest rejected` (with `upload_id`, the error class and its message). Those messages already exclude paths and content (2.2, 2.6, 2.4).
- Never section text, vectors, or the file path beyond `upload_id`.
- Through the existing `configure_logging(settings.log_level, settings.log_format)`, so worker logs share the JSON format the other services use. Celery's own logging setup is disabled so it does not replace that format.

## Compose

- `worker`: `image: hrcheck:dev` (shared image), command `celery -A hrcheck.worker.celery_app worker --concurrency=1`. Concurrency is 1 because Docling plus the bge-m3 tokenizer sit inside the 4 GB limit in STACK.md, and one handbook at a time is plenty.
- `depends_on`: `migrate` (`service_completed_successfully`), as 1.6 promised; `redis` and `embed` (`service_healthy`).
- Volumes: `uploads:/uploads`, and a new `worker-models:/home/app/.cache/huggingface` for Docling's models and the tokenizer. It is not the TEI `hf-cache` volume, which is root-owned and laid out differently. Without this volume, every restart downloads the models again.
- Environment: the Postgres credentials anchor, `ANSWER_MODEL`, `LOG_LEVEL` and `LOG_FORMAT` (same as `migrate`).
- No host port. `restart: unless-stopped`.
- `deploy.resources.limits.memory: 4g`.

## How it is checked

- **Unit tests for the task**, run in-process with the real Celery app (task called directly or with `apply`, no broker). Parsing, splitting, embedding and saving are replaced with fakes at the task module's boundary. They check:
  - the steps run in order and the document id is returned;
  - invalid `upload_id` (traversal, empty, slashes) and invalid metadata fail before parsing;
  - parsing and forbidden-content errors fail with no retry;
  - `EmbeddingUnavailableError` and `OperationalError` trigger a retry; other `EmbeddingError`s do not;
  - a soft time limit is logged and fails the job;
  - logs carry no section text.
- **One integration test**: the real fixture handbook (`tests/fixtures/handbook.pdf`), real parsing and splitting, a fake embedding client returning 1024-dim vectors, and the testcontainers Postgres from `tests/storage/conftest.py`. The stored document and chunks match the fixture. The real `embed` service runs in 2.8's end-to-end test.
- **Compose test**: the `worker` depends on `migrate` completing, mounts `uploads`, and publishes no port. The existing no-ports test still passes.
- **Startup test**: importing `celery_app` with an empty environment does not raise. Starting the worker validates `Settings`.

## Non-goals

- Queuing a job from a CLI or `make` (2.8), or from an upload page (8.4).
- Writing uploaded files into `uploads` (2.8, 8.4).
- A job status table or result backend.
- A worker health check in Compose. Nothing depends on the worker being healthy yet.
- The forbidden-content rules themselves (2.4).

## Decisions (not made by the owner)

- **Retry only transient failures and fail fast on bad input; no status table** (owner's decision).
- **Task arguments are `upload_id` plus metadata as JSON**, rather than a file path, or a database row created at upload time. A path would let a queued job read any file. A row would need the status table the owner chose not to build.
- **The upload ID is validated in the task**, even though only our own code queues jobs. Redis is a trust boundary in principle.
- **No requeue when the worker dies, plus 25 / 30-minute time limits and a 2-hour visibility timeout.** A lost job is better than a stuck queue. The numbers are first guesses for a 500-page ceiling.
- **A separate model volume for the worker**, rather than sharing TEI's.
- **3 task-level retries, 60 s backoff**, on top of the embedding client's own retries. The numbers are a guess, to be tuned once real outages are seen. They are constants, not settings, until an operator needs to change them.
- **Uploads are kept** after ingestion because 8.3 needs them.
- **`--concurrency=1`** because of the memory budget.
- **The second PR to merge wires in the 2.4 guard**, so the two tasks stay parallel.
