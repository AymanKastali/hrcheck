# 2.7 Celery app and `ingest_document` task Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A queued `hrcheck.ingest_document` job turns one uploaded policy file into a stored document version with embedded chunks, or fails with a clear, logged reason, retrying only failures that can pass on their own.

**Architecture:** A new `hrcheck.worker` package (the `(worker)` layer already in the import-linter contract): `celery_app.py` holds the Celery app, configured lazily from `Settings` so importing it needs no environment; `tasks.py` holds the task, which runs parse → split → embed → save. Retries are Celery's `autoretry_for` on two transient error types; everything else fails at once. Compose gets a `worker` service on the shared image.

**Tech Stack:** Python 3.14, Celery 5.7 (`celery[redis]`), Redis broker, Docling, httpx (`EmbeddingClient`), SQLAlchemy 2.1 + psycopg, structlog, pytest, testcontainers.

**Spec:** `docs/superpowers/specs/2026-12-17-ingest-task-design.md`

## Global Constraints

- Branch `2.7-ingest-task` from `main` (the owner commits the spec and this plan there first). One PR, titled `2.7 Celery app and ingest_document task`.
- Clean code on every change: intention-revealing names a newcomer understands without Celery jargon, small focused functions, no duplication, no dead or speculative code (no unused Celery options, no `bind=True` the task does not need).
- Production-ready: safe defaults, errors surfaced, everything covered by tests. Logs never carry secrets, section text, vectors, policy text, or a file path beyond `upload_id`.
- TDD per task: failing test first, watch it fail, then the code.
- Review before commit, never after: run the `clean-code-reviewer` agent on the staged change, fix what it finds, then commit. Commit messages start with `2.7:` and end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Context7 before using any Celery API not named in this plan.
- Task name `hrcheck.ingest_document` (public contract, producers use `send_task`). Arguments JSON only: `upload_id: str`, `metadata` = `DocumentMetadata.model_dump(mode="json")`.
- Upload IDs: ASCII letters, digits, `-`, `_` only, checked with `re.fullmatch` (no `$`, which lets a trailing newline through).
- Retries: `autoretry_for=(EmbeddingUnavailableError, OperationalError)`, `max_retries=3`, `retry_backoff=60`, `retry_jitter=True`. Constants, not settings.
- Delivery: `acks_late=True`, `worker_prefetch_multiplier=1`, `task_reject_on_worker_lost` left at its default (off), `ignore_result=True`, no result backend.
- Limits: soft 25 min (1500 s, logs `ingest timed out`), hard 30 min (1800 s); broker `visibility_timeout` 2 h (7200 s).
- Compose `worker`: `image: hrcheck:dev`, `celery -A hrcheck.worker.celery_app worker --concurrency=1`, `restart: unless-stopped`, memory limit `4g`, no host port.
- The uploaded file is never deleted by the task.
- `make lint` (prek: ruff, ty, import-linter, pytest, docker build, compose config) passes before the branch is done.
- Never merge the PR (CLAUDE.local.md). Do not tick 2.7 in PROGRESS.md: ticks happen on merge.

## Review Focus

1. **A database error logging the chunk rows.** SQLAlchemy puts statement parameters (section text, 1024 floats per row) in `DBAPIError` messages, which Celery logs on failure. The worker engine is built with `hide_parameters=True` → `test_engine_hides_sql_parameters` (Task 4).
2. **Upload IDs that look safe to a loose regex:** `"abc\n"`, an Arabic-Indic digit `"٣"`, `".."`, `"a\\b"`. Each must fail before parsing, and the rejection message must not echo the ID → `test_invalid_upload_id_fails_before_parsing` (Task 4).
3. **The same job delivered twice** (worker crash after commit, before the ack). One document row, same id, chunks not doubled → `test_running_the_same_job_twice_keeps_one_copy` (Task 5).
4. **An outage longer than every retry.** Exactly 1 + 3 attempts, then the job fails with the original error, not Celery's `MaxRetriesExceededError` → `test_transient_failure_retries_three_times_then_fails` (Task 4).
5. **A worker started with a broken environment.** It must exit non-zero with pydantic's field error, not crash-loop a child or start consuming → `test_worker_refuses_to_start_with_invalid_settings` (Task 4).

---

### Task 1: Record 2.6 in PROGRESS.md

2.6 was merged as #15 but never ticked or logged.

**Files:**
- Modify: `PROGRESS.md`

- [ ] **Step 1:** Change the 2.6 line to `- [x] 2.6 Chunk repository: ... replaces it (#15)` (text unchanged, `[x]` and ` (#15)` added).
- [ ] **Step 2:** Add as the newest log line: `- 2026-12-16: 2.6 chunk repository: \`save_document\` stores a version and its chunks in one transaction; re-saving a \`(policy_name, version)\` keeps its id and replaces its chunks; chunk pages nullable for DOCX; no text or vectors in logs (#15)`
- [ ] **Step 3: Commit** (review first) `git add PROGRESS.md && git commit -m "2.7: record 2.6 in PROGRESS.md"` plus the Co-Authored-By line.

### Task 2: `Settings.uploads_dir`

**Files:**
- Modify: `src/hrcheck/settings.py`, `.env.example`, `tests/settings_environment.py`
- Test: `tests/test_settings.py`

**Interfaces:**
- Produces: `Settings.uploads_dir: Path`, default `Path("/uploads")`, env `UPLOADS_DIR`. `Settings.settings_cached()` / `Settings.settings_clear_cache()` (inherited).

- [ ] **Step 1: Write the failing tests**

```python
def test_uploads_live_in_the_uploads_volume() -> None:
    assert Settings().uploads_dir == Path("/uploads")

def test_uploads_dir_can_be_overridden(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("UPLOADS_DIR", str(tmp_path))
    assert Settings().uploads_dir == tmp_path
```

- [ ] **Step 2:** `uv run pytest tests/test_settings.py -k uploads -v` → FAIL (`AttributeError: ... uploads_dir`).
- [ ] **Step 3:** Add `uploads_dir: Path = Path("/uploads")` to `Settings` with a one-line comment (uploaded files, named by upload ID; the Compose `uploads` volume). Add `"UPLOADS_DIR"` to `OPTIONAL_VARIABLE_NAMES` in `tests/settings_environment.py`; add a commented `# UPLOADS_DIR=` with a one-line explanation (default `/uploads`) to `.env.example`. Update the module docstring's first line to mention where uploads live.
- [ ] **Step 4:** `uv run pytest tests/test_settings.py -v` → PASS.
- [ ] **Step 5: Commit** (review first) `2.7: uploads directory setting`.

### Task 3: `EmbeddingUnavailableError`

**Files:**
- Modify: `src/hrcheck/embedding.py` (`_embed_with_retries`, new class next to `EmbeddingError`)
- Test: `tests/test_embedding.py`

**Interfaces:**
- Produces: `hrcheck.embedding.EmbeddingUnavailableError(EmbeddingError)`, raised only when the last attempt still fails transiently. Every other failure stays a plain `EmbeddingError`.

- [ ] **Step 1: Change the tests**
  - `test_gives_up_after_max_attempts`: `pytest.raises(EmbeddingUnavailableError, match=f"after {max_attempts} attempts")`.
  - `test_client_errors_fail_without_retry` and `test_unsupported_url_scheme_fails_without_retry`: add `assert not isinstance(raised.value, EmbeddingUnavailableError)` (capture `raised` where the test does not yet).
- [ ] **Step 2:** `uv run pytest tests/test_embedding.py -v` → FAIL (`ImportError: cannot import name 'EmbeddingUnavailableError'`).
- [ ] **Step 3:** Add `class EmbeddingUnavailableError(EmbeddingError)` with docstring "The embed service kept failing in ways that pass on their own (timeouts, 429, 5xx); trying again later may work." Raise it instead of `EmbeddingError` in the final `except _TransientError` of `_embed_with_retries`. Mention both errors in the module docstring.
- [ ] **Step 4:** `uv run pytest tests/test_embedding.py -v` → PASS.
- [ ] **Step 5: Commit** (review first) `2.7: tell transient embed outages apart from permanent errors`.

### Task 4: Celery app and `ingest_document` task

**Files:**
- Modify: `pyproject.toml`, `uv.lock` (`uv add "celery[redis]"`)
- Create: `src/hrcheck/worker/__init__.py` (one-line docstring: runs ingestion jobs queued on Redis), `src/hrcheck/worker/celery_app.py`, `src/hrcheck/worker/tasks.py`
- Test: `tests/worker/conftest.py`, `tests/worker/test_celery_app.py`, `tests/worker/test_tasks.py`

**Interfaces:**
- Consumes: `Settings.settings_cached()`, `Settings.uploads_dir` (Task 2); `EmbeddingClient.from_settings(settings)` as a context manager, `EmbeddingUnavailableError`, `EmbeddingError` (Task 3); `parse_document(path) -> DoclingDocument`; `split_into_sections(document) -> list[Section]`; `save_document(session, metadata, sections, embeddings) -> int`; `database_url(settings) -> URL`; `configure_logging(level, log_format)`; `DocumentMetadata`.
- Produces:
  - `hrcheck.worker.celery_app.app: Celery`, `BROKER_VISIBILITY_TIMEOUT_SECONDS = 2 * 60 * 60`.
  - `hrcheck.worker.tasks.INGEST_DOCUMENT_TASK_NAME = "hrcheck.ingest_document"`.
  - `hrcheck.worker.tasks.ingest_document(upload_id: str, metadata: dict[str, object]) -> int` (a Celery task; returns the document id).
  - `hrcheck.worker.tasks.database_engine() -> Engine` (`functools.cache`, one per worker process).
  - Constants in `tasks.py`: `MAX_RETRIES = 3`, `FIRST_RETRY_DELAY_SECONDS = 60`, `SOFT_TIME_LIMIT_SECONDS = 25 * 60`, `HARD_TIME_LIMIT_SECONDS = 30 * 60`.
  - Test helpers in `tests/worker/conftest.py`: autouse fixture `uploads_dir(monkeypatch, tmp_path) -> Path` (calls `set_minimal_settings_environment`, sets `UPLOADS_DIR` to `tmp_path`, `Settings.settings_clear_cache()` before and after); `FakeEmbeddingClient` (`from_settings(cls, settings)`, context manager, `embed(texts)` returns `[[0.1] * EMBEDDING_DIMENSIONS for _ in texts]` and records `embedded_texts`); fixture `fake_embedding(monkeypatch) -> type[FakeEmbeddingClient]` patching `hrcheck.worker.tasks.EmbeddingClient`.

- [ ] **Step 1: Add Celery.** `uv add "celery[redis]"`. Confirm it resolves to 5.7 or later (Celery 5.7 lists CPython 3.14 as supported; checked with Context7 and by running 5.7.0 on 3.14.10). `uv run python -c "import celery; print(celery.__version__)"` → `5.7.x`.

- [ ] **Step 2: Write the failing app tests** in `tests/worker/test_celery_app.py`

```python
def test_importing_the_app_needs_no_environment() -> None:
    # subprocess: [sys.executable, "-c", "import hrcheck.worker.celery_app, hrcheck.worker.tasks"],
    # env={"PATH": os.environ["PATH"]}, timeout=60
    assert result.returncode == 0, result.stderr

def test_worker_refuses_to_start_with_invalid_settings() -> None:
    # subprocess: [sys.executable, "-m", "celery", "-A", "hrcheck.worker.celery_app", "worker"],
    # env={"PATH": os.environ["PATH"]}, timeout=60
    assert result.returncode != 0
    assert "answer_model" in result.stdout + result.stderr  # pydantic names the missing field

def test_broker_is_the_configured_redis_with_one_job_per_process() -> None:
    assert app.conf.broker_url == "redis://redis:6379/0"
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.broker_transport_options == {"visibility_timeout": 7200}
    assert not app.conf.task_reject_on_worker_lost  # a job that kills its process is not requeued
    assert BROKER_VISIBILITY_TIMEOUT_SECONDS > HARD_TIME_LIMIT_SECONDS

def test_worker_loads_the_ingest_task() -> None:
    app.loader.import_default_modules()
    assert INGEST_DOCUMENT_TASK_NAME in app.tasks

def test_celery_hands_logging_setup_to_hrcheck() -> None:
    app.log.setup_logging_subsystem()
    [handler] = logging.getLogger().handlers
    assert isinstance(handler.formatter, structlog.stdlib.ProcessorFormatter)
```

  The logging test changes the root logger and `sys.excepthook`: restore them the way `tests/test_logging_setup.py` does.

- [ ] **Step 3: Write the failing task tests** in `tests/worker/test_tasks.py`. A `pipeline` fixture patches `parse_document`, `split_into_sections` and `save_document` on `hrcheck.worker.tasks` with recording fakes (and uses `fake_embedding`), records step names in order into `pipeline.steps`, and lets a test set the exception any step raises (a callable per step, so a step can fail once and then work). It writes `uploads_dir / UPLOAD_ID`. Constants: `UPLOAD_ID = "0f8e-upload_1"`, `STORED_DOCUMENT_ID = 42`, `SECTION_TEXT = "3.1 Annual leave\nEmployees get 22 days."`, `LEAVE_METADATA = DocumentMetadata(...).model_dump(mode="json")`. Jobs run with `ingest_document.apply(args=(upload_id, metadata))` (real app, no broker; `apply` runs retries at once, without waiting). `attempts` = number of `parse` calls.

```python
def test_steps_run_in_order_and_return_the_document_id(pipeline, uploads_dir) -> None:
    result = ingest_document.apply(args=(UPLOAD_ID, LEAVE_METADATA))
    assert result.successful() and result.result == STORED_DOCUMENT_ID
    assert pipeline.steps == ["parse", "split", "embed", "save"]
    assert pipeline.parsed_path == uploads_dir / UPLOAD_ID
    assert pipeline.saved_metadata == DocumentMetadata.model_validate(LEAVE_METADATA)
    assert len(pipeline.saved_embeddings) == len(pipeline.saved_sections)
    assert (uploads_dir / UPLOAD_ID).exists()  # kept for jump-to-citation (8.3)

@pytest.mark.parametrize("upload_id", ["", "../etc/passwd", "a/b", "a\\b", "..", "abc\n", "٣"])
def test_invalid_upload_id_fails_before_parsing(pipeline, upload_id) -> None:
    result = ingest_document.apply(args=(upload_id, LEAVE_METADATA))
    assert result.failed() and isinstance(result.result, ValueError)
    assert pipeline.steps == []
    assert upload_id not in str(result.result) or upload_id == ""

@pytest.mark.parametrize("metadata", [<country missing>, <extra field>, <"everyone" plus "manager">, "not a dict"])
def test_invalid_metadata_fails_before_parsing(pipeline, metadata) -> None:
    # failed, ValidationError, pipeline.steps == []

def test_missing_upload_fails_without_retry(pipeline, uploads_dir) -> None:
    (uploads_dir / UPLOAD_ID).unlink()
    # failed, isinstance(result.result, FileNotFoundError), str(uploads_dir) not in str(result.result)

@pytest.mark.parametrize(("step", "error"), [("parse", DocumentParsingError("no text found")),
                                              ("save", ValueError("a document needs at least one section")),
                                              ("embed", EmbeddingError("embed service rejected the request: HTTP 422")),
                                              ("split", RuntimeError("unexpected"))])
def test_failures_that_would_repeat_are_not_retried(pipeline, step, error) -> None:
    # failed, result.result is error, pipeline.attempts == 1

@pytest.mark.parametrize(("step", "error"), [("embed", EmbeddingUnavailableError("still failing after 3 attempts")),
                                              ("save", OperationalError("INSERT", {}, Exception("server closed the connection")))])
def test_transient_failure_retries_three_times_then_fails(pipeline, step, error) -> None:
    # failed, type(result.result) is type(error), pipeline.attempts == MAX_RETRIES + 1

def test_transient_failure_then_success_returns_the_document_id(pipeline) -> None:
    # embed raises EmbeddingUnavailableError once, then works: successful, == STORED_DOCUMENT_ID, attempts == 2

def test_soft_time_limit_is_logged_and_fails_the_job(pipeline) -> None:
    # parse raises SoftTimeLimitExceeded(); with capture_logs() as events:
    # failed, attempts == 1, an event "ingest timed out" with upload_id == UPLOAD_ID

def test_rejection_is_logged_with_its_reason(pipeline) -> None:
    # parse raises DocumentParsingError("no text found"):
    # event "ingest rejected", upload_id == UPLOAD_ID, error == "DocumentParsingError", reason == "no text found"

def test_success_logs_metadata_but_no_section_text(pipeline, caplog) -> None:
    # caplog at DEBUG plus capture_logs():
    # "ingest started" has upload_id, policy_name, version;
    # "ingest finished" has upload_id, policy_name, version, document_id == 42, section_count, duration_seconds;
    # SECTION_TEXT not in str(events) and not in caplog.text

def test_task_options_match_the_retry_and_delivery_policy() -> None:
    assert ingest_document.name == "hrcheck.ingest_document"
    assert ingest_document.autoretry_for == (EmbeddingUnavailableError, OperationalError)
    assert ingest_document.max_retries == 3
    assert ingest_document.retry_backoff == 60
    assert ingest_document.retry_jitter is True
    assert ingest_document.soft_time_limit == 1500
    assert ingest_document.time_limit == 1800
    assert ingest_document.acks_late is True
    assert ingest_document.ignore_result is True

def test_engine_hides_sql_parameters() -> None:
    # A failed insert must not log chunk text or vectors.
    assert database_engine().hide_parameters is True
```

- [ ] **Step 4:** `uv run pytest tests/worker -v` → FAIL (`ModuleNotFoundError: hrcheck.worker`).

- [ ] **Step 5: Implement `celery_app.py`.**
  - `app = Celery("hrcheck", include=["hrcheck.worker.tasks"])`; `app.conf.update(worker_prefetch_multiplier=1, broker_transport_options={"visibility_timeout": BROKER_VISIBILITY_TIMEOUT_SECONDS})`. `conf.update` stays pending until first use, so import reads no environment.
  - `@app.on_configure.connect` handler (e.g. `_use_configured_redis(sender: Celery, **_: object) -> None`): `sender.conf.broker_url = str(Settings.settings_cached().redis_url)`. Celery fires it on the first config read, at worker start or the first `apply`, so a bad environment stops the worker there.
  - `@signals.setup_logging.connect` handler (e.g. `_use_hrcheck_logging(**_: object) -> None`): `settings = Settings.settings_cached()`; `configure_logging(settings.log_level, settings.log_format)`. Connecting it stops Celery from configuring logging itself, so `worker_hijack_root_logger` does not apply; leave it unset. Prefork children inherit the configuration.
  - Module docstring: how to start it, why config is lazy, why logging is handed over.

- [ ] **Step 6: Implement `tasks.py`.**
  - The `@app.task(...)` options and values exactly as `test_task_options_match_the_retry_and_delivery_policy` asserts. No `bind`.
  - `ingest_document` body: `try` running a private `_ingest(upload_id, metadata) -> int`; `except (ValueError, FileNotFoundError)` → `logger.warning("ingest rejected", error=type(e).__name__, reason=str(e))` and re-raise; `except SoftTimeLimitExceeded` → `logger.error("ingest timed out")` and re-raise. Retryable and unexpected errors go through untouched, to `autoretry_for` or to Celery's failure log, which includes a traceback. `pydantic.ValidationError` is a `ValueError`, so bad metadata counts as rejected.
  - `_ingest`: settings; `path = _upload_path(upload_id, settings.uploads_dir)`; `document_metadata = DocumentMetadata.model_validate(metadata)`; then, inside `structlog.contextvars.bound_contextvars(upload_id=upload_id)` (so parse/split/save lines carry it too): `ingest started` → `parse_document` → `split_into_sections` → `with EmbeddingClient.from_settings(settings) as client: client.embed([s.text for s in sections])` → `with Session(database_engine()) as session: save_document(...)` → `ingest finished` with `duration_seconds` from `time.monotonic()`. Bind `upload_id` only after it passes the check: an invalid ID is never logged. The rejection log for a bad ID therefore has no `upload_id`. For later rejections, put the `try` inside the bound context, or bind explicitly, so `test_rejection_is_logged_with_its_reason` sees it.
  - `_upload_path(upload_id: str, uploads_dir: Path) -> Path`: `UPLOAD_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")`, `fullmatch` or `ValueError("upload id may only contain letters, digits, - and _")`. If `not path.is_file()`, raise `FileNotFoundError("no uploaded file for this upload id")`. Neither message echoes the ID or the path.
  - `database_engine()`: `@cache`, `create_engine(database_url(Settings.settings_cached()), hide_parameters=True)`, with a one-line comment on why (Review Focus 1). It is lazy and per process, so it is built in the prefork child, never shared across a fork.

- [ ] **Step 7:** `uv run pytest tests/worker -v` → PASS. `uv run lint-imports` → contracts kept. `uv run ty check` → clean.
- [ ] **Step 8: Commit** (review first) `2.7: Celery app and ingest_document task`.

### Task 5: Integration test on the fixture handbook

**Files:**
- Move: `tests/storage/conftest.py` → `tests/conftest.py` (`git mv`; `PYPROJECT = Path(__file__).parents[1] / "pyproject.toml"`), so `tests/worker` shares the testcontainers `engine` fixture.
- Test: `tests/worker/test_ingest_handbook.py`

**Interfaces:**
- Consumes: `ingest_document`, `database_engine` (Task 4); `engine` fixture; `uploads_dir`, `fake_embedding` (Task 4 conftest).

- [ ] **Step 1: Move the conftest** and run `uv run pytest tests/storage -q` → still PASS.
- [ ] **Step 2: Write the tests.** A fixture copies `tests/fixtures/handbook.pdf` to `uploads_dir / "handbook-upload"` and monkeypatches `hrcheck.worker.tasks.database_engine` to return the `engine` fixture. Real parsing and splitting.

```python
def test_handbook_is_stored_with_its_sections(engine, fake_embedding, handbook_upload) -> None:
    result = ingest_document.apply(args=("handbook-upload", HANDBOOK_METADATA))
    assert result.successful()
    with Session(engine) as session:
        document = session.get(Document, result.result)
        chunks = <chunks of document, ordered by position>
    assert document.policy_name == HANDBOOK_METADATA["policy_name"]
    assert [c.text for c in chunks] == fake_embedding.embedded_texts   # what was embedded is what was stored
    annual_leave = next(c for c in chunks if c.section_path == ["3 Leave", "3.1 Annual leave"])
    assert annual_leave.page_start == 3
    assert all(len(c.embedding) == EMBEDDING_DIMENSIONS for c in chunks)

def test_running_the_same_job_twice_keeps_one_copy(engine, fake_embedding, handbook_upload) -> None:
    # use a different version from the first test; run twice
    # same document id; one documents row for (policy_name, version); chunk count unchanged
```

- [ ] **Step 3:** `uv run pytest tests/worker/test_ingest_handbook.py -v` → PASS. These tests cover code that already exists, so they should pass at once. If either fails, debug before going on (superpowers:systematic-debugging).
- [ ] **Step 4: Commit** (review first) `2.7: ingest the fixture handbook end to end with a fake embedder`.

### Task 6: Image directories and the Compose `worker`

**Files:**
- Modify: `Dockerfile`, `compose.yaml`
- Test: `tests/test_compose.py`

- [ ] **Step 1: Write the failing compose test**

```python
def test_worker_starts_after_migrate_and_keeps_uploads(services) -> None:
    worker = services["worker"]
    assert worker["image"] == "hrcheck:dev"
    assert worker["command"] == ["celery", "-A", "hrcheck.worker.celery_app", "worker", "--concurrency=1"]
    assert worker["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert worker["depends_on"]["redis"]["condition"] == "service_healthy"
    assert worker["depends_on"]["embed"]["condition"] == "service_healthy"
    mounts = {(v["source"], v["target"]) for v in worker["volumes"]}
    assert mounts == {("uploads", "/uploads"), ("worker-models", "/home/app/.cache/huggingface")}
    assert "ports" not in worker
    assert worker["restart"] == "unless-stopped"
    assert worker["deploy"]["resources"]["limits"]["memory"] == str(4 * 1024**3)  # rendered in bytes
```

- [ ] **Step 2:** `uv run pytest tests/test_compose.py -v` → FAIL (`KeyError: 'worker'`).
- [ ] **Step 3: Compose.** Add the `worker` service after `migrate`: `image: hrcheck:dev` (no `build`; `migrate` builds the shared image), the command as a list, `environment` with `<<: *postgres-credentials`, `ANSWER_MODEL`, `LOG_LEVEL`, `LOG_FORMAT` written as in `migrate`, `depends_on` as tested, the two volumes, `restart: unless-stopped`, `deploy.resources.limits.memory: 4g`. Comment why concurrency is 1 (Docling plus the tokenizer inside 4 GB) and why `worker-models` is not TEI's `hf-cache` (root-owned, different layout). Add `uploads:` and `worker-models:` under top-level `volumes`. Update 1.6's comment on `migrate` only if it lists pending dependants.
- [ ] **Step 4: Dockerfile.** Before `USER app`: `RUN mkdir -p /uploads /home/app/.cache/huggingface && chown app:app /uploads /home/app/.cache /home/app/.cache/huggingface`, with a comment: a new named volume takes the owner of the directory it is mounted on.
- [ ] **Step 5:** `uv run pytest tests/test_compose.py -v` → PASS (the no-ports test included).
- [ ] **Step 6: Check volume ownership in the image.** `make image && docker compose --env-file .env.example run --rm --no-deps --entrypoint stat worker -c %U /uploads /home/app/.cache/huggingface` → prints `app` twice. Then `docker volume rm` the two volumes Compose created for this check.
- [ ] **Step 7: Commit** (review first) `2.7: worker service with uploads and model volumes`.

### Task 7 (conditional): Wire the 2.4 forbidden-content guard

Do this only if, after `git fetch && git rebase origin/main`, `src/hrcheck/ingestion/content_guard.py` exists on `main`. Otherwise skip it: 2.4's PR adds the call. `ForbiddenContentError` is a `ValueError`, so it already counts as a rejection that is never retried.

**Files:**
- Modify: `src/hrcheck/worker/tasks.py`, `tests/worker/test_tasks.py`

**Interfaces:**
- Consumes: `hrcheck.ingestion.content_guard.reject_forbidden_content(document: DoclingDocument) -> None`, `ForbiddenContentError(ValueError)`.

- [ ] **Step 1: Tests.** The `pipeline` fixture also fakes `reject_forbidden_content` as step `"guard"`. `test_steps_run_in_order_and_return_the_document_id` expects `["parse", "guard", "split", "embed", "save"]`. New test:

```python
def test_forbidden_content_fails_before_splitting_without_retry(pipeline) -> None:
    # guard raises ForbiddenContentError("<2.4's message>")
    # failed, isinstance(result.result, ForbiddenContentError), attempts == 1,
    # pipeline.steps == ["parse", "guard"]; "ingest rejected" logged with error == "ForbiddenContentError"
```

- [ ] **Step 2:** `uv run pytest tests/worker/test_tasks.py -v` → FAIL.
- [ ] **Step 3:** Call `reject_forbidden_content(document)` between `parse_document` and `split_into_sections`.
- [ ] **Step 4:** `uv run pytest tests/worker -v` → PASS.
- [ ] **Step 5: Commit** (review first) `2.7: reject forbidden content before splitting`.

---

## Finishing the branch

- [ ] `git fetch && git rebase origin/main` (then Task 7 if it applies). `make lint` → every hook passes.
- [ ] Optional manual smoke test, if the stack can run here: `docker compose up -d worker`, then `docker compose logs worker` shows JSON lines (Celery's banner and `celery@... ready` lines included) and no Settings error. Then `docker compose down`.
- [ ] `git push -u origin 2.7-ingest-task`. Open the PR `2.7 Celery app and ingest_document task`: what landed, the spec link, whether 2.4 was wired. End the body with the Claude Code attribution line.
- [ ] Wait for CI. Report the PR link and its status, then stop. Do not merge, and do not tick 2.7.
