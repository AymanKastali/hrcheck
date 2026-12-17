import logging
from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING

import pytest
import structlog
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.exc import OperationalError
from structlog.testing import capture_logs

from hrcheck.document_metadata import DocumentMetadata, EmployeeGroup
from hrcheck.embedding import EmbeddingError, EmbeddingUnavailableError
from hrcheck.ingestion.content_guard import ForbiddenContentError
from hrcheck.ingestion.parsing import DocumentParsingError
from hrcheck.ingestion.splitting import Section

# The module, not the task: pytest reads module globals while collecting, and reading the lazy
# task configures the app before the fixtures have set the environment.
from hrcheck.worker import tasks
from hrcheck.worker.tasks import MAX_RETRIES, database_engine

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from contextlib import AbstractContextManager
    from pathlib import Path

    from celery.result import EagerResult
    from conftest import FakeEmbeddingClient
    from structlog.typing import EventDict

    from hrcheck.storage.chunk_repository import SectionToStore

    type StepFailure = Callable[[], BaseException | None]

UPLOAD_ID = "0f8e-upload_1"
STORED_DOCUMENT_ID = 42
# Made up; checked against every log line.
SECTION_TEXT = "3.1 Annual leave\nEmployees get 22 days."
LEAVE_METADATA = DocumentMetadata(
    policy_name="Leave policy",
    version="v1",
    effective_date=date(2026, 1, 1),
    country="AE",
    employee_groups=frozenset({EmployeeGroup.EVERYONE}),
).model_dump(mode="json")
PARSED_DOCUMENT = object()  # stands in for the DoclingDocument, which only the fakes see

# Celery's options, as the task reads them.
ONE_MINUTE = 60
TWENTY_FIVE_MINUTES = 1500
THIRTY_MINUTES = 1800


@dataclass
class FakePipeline:
    """Records each step of the job in order; `failures[step]` says what that step raises."""

    steps: list[str] = field(default_factory=list)
    failures: dict[str, StepFailure] = field(default_factory=dict)
    parsed_path: Path | None = None
    saved_metadata: DocumentMetadata | None = None
    saved_sections: Sequence[SectionToStore] = ()
    saved_embeddings: Sequence[list[float]] = ()

    @property
    def attempts(self) -> int:
        return self.steps.count("parse")

    def run_step(self, step: str) -> None:
        self.steps.append(step)
        failure = self.failures.get(step, lambda: None)()
        if failure is not None:
            raise failure


def always(error: BaseException) -> StepFailure:
    return lambda: error


def once(error: BaseException) -> StepFailure:
    remaining = [error]
    return lambda: remaining.pop() if remaining else None


@pytest.fixture
def pipeline(
    monkeypatch: pytest.MonkeyPatch,
    uploads_dir: Path,
    fake_embedding: type[FakeEmbeddingClient],
) -> FakePipeline:
    pipeline = FakePipeline()
    (uploads_dir / UPLOAD_ID).write_bytes(b"%PDF-1.7")

    def parse(path: Path) -> object:
        pipeline.run_step("parse")
        pipeline.parsed_path = path
        return PARSED_DOCUMENT

    def guard(document: object) -> None:
        assert document is PARSED_DOCUMENT
        pipeline.run_step("guard")

    def split(document: object) -> list[Section]:
        assert document is PARSED_DOCUMENT
        pipeline.run_step("split")
        return [Section(("Leave", "Annual leave"), 3, 3, SECTION_TEXT)]

    real_fake_embed = fake_embedding.embed

    def embed(client: FakeEmbeddingClient, texts: Sequence[str]) -> list[list[float]]:
        pipeline.run_step("embed")
        return real_fake_embed(client, texts)

    def save(
        _session: object,
        metadata: DocumentMetadata,
        sections: Sequence[SectionToStore],
        embeddings: Sequence[list[float]],
    ) -> int:
        pipeline.run_step("save")
        pipeline.saved_metadata = metadata
        pipeline.saved_sections = sections
        pipeline.saved_embeddings = embeddings
        return STORED_DOCUMENT_ID

    monkeypatch.setattr("hrcheck.worker.tasks.parse_document", parse)
    monkeypatch.setattr("hrcheck.worker.tasks.reject_forbidden_content", guard)
    monkeypatch.setattr("hrcheck.worker.tasks.split_into_sections", split)
    monkeypatch.setattr(fake_embedding, "embed", embed)
    monkeypatch.setattr("hrcheck.worker.tasks.save_document", save)
    return pipeline


def run_job(upload_id: str = UPLOAD_ID, metadata: object = LEAVE_METADATA) -> EagerResult:
    # No broker: apply runs the job here, and its retries at once.
    return tasks.ingest_document.apply(args=(upload_id, metadata))


def captured_events() -> AbstractContextManager[list[EventDict]]:
    # With context merged in, as configure_logging does.
    return capture_logs(processors=[structlog.contextvars.merge_contextvars])


def events_named(events: list[EventDict], name: str) -> list[EventDict]:
    return [event for event in events if event["event"] == name]


def test_steps_run_in_order_and_return_the_document_id(
    pipeline: FakePipeline, uploads_dir: Path
) -> None:
    result = run_job()

    assert result.successful()
    assert result.result == STORED_DOCUMENT_ID
    assert pipeline.steps == ["parse", "guard", "split", "embed", "save"]
    assert pipeline.parsed_path == uploads_dir / UPLOAD_ID
    assert pipeline.saved_metadata == DocumentMetadata.model_validate(LEAVE_METADATA)
    assert len(pipeline.saved_embeddings) == len(pipeline.saved_sections)
    assert (uploads_dir / UPLOAD_ID).exists()  # kept for jump-to-citation (8.3)


@pytest.mark.parametrize(
    "upload_id",
    ["", "../etc/passwd", "a/b", "a\\b", "..", "abc\n", "٣"],
    ids=["empty", "traversal", "slash", "backslash", "parent", "newline", "non-ascii digit"],
)
def test_invalid_upload_id_fails_before_parsing(pipeline: FakePipeline, upload_id: str) -> None:
    result = run_job(upload_id=upload_id)

    assert result.failed()
    assert isinstance(result.result, ValueError)
    assert pipeline.steps == []
    is_echoed = upload_id != "" and upload_id in str(result.result)
    assert not is_echoed


@pytest.mark.parametrize(
    "metadata",
    [
        {key: value for key, value in LEAVE_METADATA.items() if key != "country"},
        LEAVE_METADATA | {"department": "HR"},
        LEAVE_METADATA | {"employee_groups": ["everyone", "manager"]},
        "not a dict",
    ],
    ids=["country missing", "extra field", "everyone with another group", "not a dict"],
)
def test_invalid_metadata_fails_before_parsing(pipeline: FakePipeline, metadata: object) -> None:
    result = run_job(metadata=metadata)

    assert result.failed()
    assert isinstance(result.result, ValueError)
    assert pipeline.steps == []


@pytest.mark.usefixtures("pipeline")
def test_invalid_metadata_values_stay_out_of_the_error_and_logs(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    secret_value = "SECRET-NAME"
    # Not a country code, so pydantic's own message would quote it.
    metadata = LEAVE_METADATA | {"country": secret_value}

    with captured_events() as events:
        result = run_job(metadata=metadata)

    assert str(result.result) == "invalid metadata: country"
    assert secret_value not in str(events)
    assert secret_value not in caplog.text


def test_missing_upload_fails_without_retry(pipeline: FakePipeline, uploads_dir: Path) -> None:
    (uploads_dir / UPLOAD_ID).unlink()

    result = run_job()

    assert result.failed()
    assert isinstance(result.result, FileNotFoundError)
    assert str(uploads_dir) not in str(result.result)
    assert pipeline.steps == []


@pytest.mark.parametrize(
    ("step", "error"),
    [
        ("parse", DocumentParsingError("no text found")),
        ("save", ValueError("a document needs at least one section")),
        ("embed", EmbeddingError("embed service rejected the request: HTTP 422")),
        ("split", RuntimeError("unexpected")),
    ],
    ids=["unreadable file", "no sections", "embed request refused", "unexpected error"],
)
def test_only_transient_failures_are_retried(
    pipeline: FakePipeline, step: str, error: Exception
) -> None:
    pipeline.failures[step] = always(error)

    result = run_job()

    assert result.failed()
    assert result.result is error
    assert pipeline.attempts == 1


@pytest.mark.parametrize(
    ("step", "error"),
    [
        ("embed", EmbeddingUnavailableError("still failing after 3 attempts")),
        ("save", OperationalError("INSERT", {}, Exception("server closed the connection"))),
    ],
    ids=["embed service down", "database down"],
)
def test_transient_failure_retries_three_times_then_fails(
    pipeline: FakePipeline, step: str, error: Exception
) -> None:
    pipeline.failures[step] = always(error)

    result = run_job()

    assert result.failed()
    assert type(result.result) is type(error)
    assert pipeline.attempts == MAX_RETRIES + 1


def test_transient_failure_then_success_returns_the_document_id(pipeline: FakePipeline) -> None:
    pipeline.failures["embed"] = once(EmbeddingUnavailableError("still failing after 3 attempts"))

    result = run_job()

    assert result.successful()
    assert result.result == STORED_DOCUMENT_ID
    assert pipeline.attempts == 2  # noqa: PLR2004 - the failed attempt, then the one that worked


def test_soft_time_limit_is_logged_and_fails_the_job(pipeline: FakePipeline) -> None:
    pipeline.failures["parse"] = always(SoftTimeLimitExceeded())

    with captured_events() as events:
        result = run_job()

    assert result.failed()
    assert pipeline.attempts == 1
    [timed_out] = events_named(events, "ingest timed out")
    assert timed_out["upload_id"] == UPLOAD_ID


def test_rejection_is_logged_with_its_reason(pipeline: FakePipeline) -> None:
    pipeline.failures["parse"] = always(DocumentParsingError("no text found"))

    with captured_events() as events:
        run_job()

    [rejected] = events_named(events, "ingest rejected")
    assert rejected["upload_id"] == UPLOAD_ID
    assert rejected["error"] == "DocumentParsingError"
    assert rejected["reason"] == "no text found"


def test_missing_upload_is_logged_with_its_upload_id(
    pipeline: FakePipeline, uploads_dir: Path
) -> None:
    (uploads_dir / UPLOAD_ID).unlink()

    with captured_events() as events:
        run_job()

    [rejected] = events_named(events, "ingest rejected")
    assert rejected["upload_id"] == UPLOAD_ID
    assert rejected["error"] == "FileNotFoundError"
    assert pipeline.steps == []


@pytest.mark.usefixtures("pipeline")
def test_invalid_upload_id_is_rejected_without_logging_it() -> None:
    with captured_events() as events:
        run_job(upload_id="../etc/passwd")

    [rejected] = events_named(events, "ingest rejected")
    assert "upload_id" not in rejected
    assert "task_id" in rejected


@pytest.mark.usefixtures("pipeline")
def test_success_logs_metadata_but_no_section_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    with captured_events() as events:
        result = run_job()

    [started] = events_named(events, "ingest started")
    assert started["task_id"] == result.id
    assert started["upload_id"] == UPLOAD_ID
    assert started["policy_name"] == "Leave policy"
    assert started["version"] == "v1"
    [finished] = events_named(events, "ingest finished")
    assert finished["upload_id"] == UPLOAD_ID
    assert finished["policy_name"] == "Leave policy"
    assert finished["version"] == "v1"
    assert finished["document_id"] == STORED_DOCUMENT_ID
    assert finished["section_count"] == 1
    assert "duration_seconds" in finished
    assert SECTION_TEXT not in str(events)
    assert SECTION_TEXT not in caplog.text


def test_task_options_match_the_retry_and_delivery_policy() -> None:
    assert tasks.ingest_document.name == "hrcheck.ingest_document"
    assert tasks.ingest_document.autoretry_for == (EmbeddingUnavailableError, OperationalError)
    assert tasks.ingest_document.max_retries == MAX_RETRIES
    assert tasks.ingest_document.retry_backoff == ONE_MINUTE
    assert tasks.ingest_document.retry_jitter is True
    assert tasks.ingest_document.soft_time_limit == TWENTY_FIVE_MINUTES
    assert tasks.ingest_document.time_limit == THIRTY_MINUTES
    assert tasks.ingest_document.acks_late is True
    assert tasks.ingest_document.ignore_result is True


def test_engine_hides_sql_parameters_and_pings_pooled_connections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine_options: dict[str, object] = {}
    monkeypatch.setattr(
        "hrcheck.worker.tasks.create_engine", lambda _url, **options: engine_options.update(options)
    )
    database_engine.cache_clear()
    try:
        database_engine()
    finally:
        database_engine.cache_clear()

    # A failed insert must not log chunk text or vectors.
    assert engine_options["hide_parameters"] is True
    # A connection that died while the worker sat idle must not cost a retry.
    assert engine_options["pool_pre_ping"] is True


def test_forbidden_content_fails_before_splitting_without_retry(pipeline: FakePipeline) -> None:
    rejection = ForbiddenContentError("looks like a filled-in employee record (name, net pay)")
    pipeline.failures["guard"] = always(rejection)

    with captured_events() as events:
        result = run_job()

    assert result.failed()
    assert result.result is rejection
    assert pipeline.attempts == 1
    assert pipeline.steps == ["parse", "guard"]
    [rejected] = events_named(events, "ingest rejected")
    assert rejected["error"] == "ForbiddenContentError"
