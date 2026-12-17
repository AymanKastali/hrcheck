import errno
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, BinaryIO

import pytest
from kombu.exceptions import OperationalError
from settings_environment import REQUIRED_VARIABLES
from structlog.testing import capture_logs

from hrcheck.document_metadata import DocumentMetadata, EmployeeGroup
from hrcheck.ingestion.parsing import MAX_FILE_BYTES
from hrcheck.settings import Settings
from hrcheck.worker.queue_ingest import FAILURE_EXIT_CODE, main, queue_document
from hrcheck.worker.tasks import UPLOAD_ID_PATTERN

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

HANDBOOK_PDF = Path(__file__).parents[1] / "fixtures" / "handbook.pdf"
LEAVE_METADATA = DocumentMetadata(
    policy_name="Leave policy",
    version="v1",
    effective_date=date(2026, 1, 1),
    country="AE",
    employee_groups=frozenset({EmployeeGroup.EVERYONE}),
).model_dump(mode="json")
QUEUED_TASK_ID = "task-1"
# Nothing listens on port 1, so a connection is refused at once.
UNREACHABLE_REDIS_URL = "redis://127.0.0.1:1/0"
FAIL_FAST_SECONDS = 10
SUBPROCESS_TIMEOUT_SECONDS = 60


@dataclass
class FakeIngestTask:
    """Stands in for `ingest_document`, recording what was queued; `failure` is raised instead."""

    queued_args: list[tuple[object, ...]] = field(default_factory=list)
    failure: BaseException | None = None

    def apply_async(self, args: tuple[object, ...], **_publish_options: object) -> SimpleNamespace:
        if self.failure is not None:
            raise self.failure
        self.queued_args.append(args)
        return SimpleNamespace(id=QUEUED_TASK_ID)


@pytest.fixture
def ingest_task(monkeypatch: pytest.MonkeyPatch) -> FakeIngestTask:
    fake_task = FakeIngestTask()
    monkeypatch.setattr("hrcheck.worker.queue_ingest.ingest_document", fake_task)
    return fake_task


@pytest.fixture(autouse=True)
def logging_levels(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, str]]]:
    # The real setup would cache this module's logger globally and hide later tests' events;
    # captured events stay off stdout, where structlog prints them until logging is configured.
    configured: list[tuple[str, str]] = []
    monkeypatch.setattr(
        "hrcheck.worker.queue_ingest.configure_logging",
        lambda level, log_format: configured.append((level, log_format)),
    )
    with capture_logs():
        yield configured


@pytest.fixture
def metadata_file(tmp_path: Path) -> Path:
    path = tmp_path / "metadata.json"
    path.write_text(json.dumps(LEAVE_METADATA))
    return path


@pytest.fixture
def uploads_dir(monkeypatch: pytest.MonkeyPatch, uploads_dir: Path) -> Path:
    # Overrides the conftest fixture, whose directory (tmp_path) becomes the parent here: apart
    # from the test's inputs, so an empty uploads directory means nothing was stored.
    parent = uploads_dir
    directory = parent / "uploads"
    directory.mkdir()
    monkeypatch.setenv("UPLOADS_DIR", str(directory))
    Settings.settings_clear_cache()
    return directory


@dataclass
class UploadsAndQueue:
    uploads_dir: Path
    ingest_task: FakeIngestTask

    def are_untouched(self) -> bool:
        nothing_stored = not any(self.uploads_dir.iterdir())
        nothing_queued = not self.ingest_task.queued_args
        return nothing_stored and nothing_queued


@pytest.fixture
def uploads_and_queue(ingest_task: FakeIngestTask, uploads_dir: Path) -> UploadsAndQueue:
    return UploadsAndQueue(uploads_dir, ingest_task)


def run_main(*arguments: Path) -> int:
    return main([str(argument) for argument in arguments])


def test_valid_upload_is_stored_and_queued(
    ingest_task: FakeIngestTask,
    metadata_file: Path,
    uploads_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run_main(HANDBOOK_PDF, metadata_file)

    [stored] = list(uploads_dir.iterdir())
    assert exit_code == 0
    assert UPLOAD_ID_PATTERN.fullmatch(stored.name)
    assert stored.read_bytes() == HANDBOOK_PDF.read_bytes()
    assert ingest_task.queued_args == [(stored.name, LEAVE_METADATA)]
    output_lines = capsys.readouterr().out.splitlines()
    assert output_lines[0] == f"upload_id={stored.name} task_id={QUEUED_TASK_ID}"
    assert "docker compose logs -f worker" in output_lines[1]


@pytest.mark.usefixtures("ingest_task")
def test_logging_is_configured_from_settings(
    monkeypatch: pytest.MonkeyPatch, metadata_file: Path, logging_levels: list[tuple[str, str]]
) -> None:
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("LOG_FORMAT", "console")
    Settings.settings_clear_cache()

    run_main(HANDBOOK_PDF, metadata_file)

    assert logging_levels == [("DEBUG", "console")]


@pytest.mark.usefixtures("ingest_task")
def test_each_run_gets_its_own_upload_id(metadata_file: Path, uploads_dir: Path) -> None:
    first = queue_document(HANDBOOK_PDF, metadata_file, uploads_dir)
    second = queue_document(HANDBOOK_PDF, metadata_file, uploads_dir)

    assert first.upload_id != second.upload_id
    assert {path.name for path in uploads_dir.iterdir()} == {first.upload_id, second.upload_id}


@pytest.mark.parametrize(
    ("metadata_text", "failing_field"),
    [
        ("{not json", "(whole payload)"),
        (json.dumps({k: v for k, v in LEAVE_METADATA.items() if k != "version"}), "version"),
        (json.dumps(LEAVE_METADATA | {"salary": "1000"}), "salary"),
        (json.dumps(LEAVE_METADATA | {"country": "XX"}), "country"),
    ],
    ids=["invalid JSON", "version missing", "unknown field", "unknown country"],
)
def test_invalid_metadata_is_rejected_before_storing(
    uploads_and_queue: UploadsAndQueue,
    metadata_file: Path,
    capsys: pytest.CaptureFixture[str],
    metadata_text: str,
    failing_field: str,
) -> None:
    metadata_file.write_text(metadata_text)

    exit_code = run_main(HANDBOOK_PDF, metadata_file)

    errors = capsys.readouterr().err
    assert exit_code == FAILURE_EXIT_CODE
    assert errors.startswith("invalid metadata:")
    assert failing_field in errors
    assert "XX" not in errors
    assert uploads_and_queue.are_untouched()


def test_unreadable_metadata_file_is_rejected(
    ingest_task: FakeIngestTask, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_code = run_main(HANDBOOK_PDF, tmp_path / "missing.json")

    assert exit_code == FAILURE_EXIT_CODE
    assert (
        capsys.readouterr().err
        == "cannot read the metadata file (it must be readable by uid 1000)\n"
    )
    assert ingest_task.queued_args == []


def missing_document(tmp_path: Path) -> Path:
    return tmp_path / "missing.pdf"


def directory_document(tmp_path: Path) -> Path:
    directory = tmp_path / "folder.pdf"
    directory.mkdir()
    return directory


def unreadable_document(tmp_path: Path) -> Path:
    if os.geteuid() == 0:
        pytest.skip("root reads files whatever their permissions")
    document = tmp_path / "locked.pdf"
    document.write_bytes(HANDBOOK_PDF.read_bytes())
    document.chmod(0)
    return document


def oversized_document(tmp_path: Path) -> Path:
    document = tmp_path / "huge.pdf"
    with document.open("wb") as file:
        file.truncate(MAX_FILE_BYTES + 1)  # sparse, so the test writes almost nothing
    return document


@pytest.fixture
def document(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    make_document: Callable[[Path], Path] = request.param
    return make_document(tmp_path)


@pytest.mark.parametrize(
    ("document", "expected_error"),
    [
        (missing_document, "the document is missing or not a regular file"),
        (directory_document, "the document is missing or not a regular file"),
        (unreadable_document, "cannot read the document (it must be readable by uid 1000)"),
        (oversized_document, "the document is over the 50 MiB limit"),  # MAX_FILE_BYTES
    ],
    ids=["missing", "a directory", "unreadable", "over the size limit"],
    indirect=["document"],
)
def test_unusable_document_is_rejected_before_storing(
    uploads_and_queue: UploadsAndQueue,
    metadata_file: Path,
    capsys: pytest.CaptureFixture[str],
    document: Path,
    expected_error: str,
) -> None:
    exit_code = run_main(document, metadata_file)

    assert exit_code == FAILURE_EXIT_CODE
    assert capsys.readouterr().err == f"{expected_error}\n"
    assert uploads_and_queue.are_untouched()


def test_unreachable_queue_removes_the_stored_file(
    ingest_task: FakeIngestTask,
    metadata_file: Path,
    uploads_dir: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    ingest_task.failure = OperationalError("connection refused")

    exit_code = run_main(HANDBOOK_PDF, metadata_file)

    assert exit_code == FAILURE_EXIT_CODE
    assert capsys.readouterr().err == "could not reach the job queue\n"
    assert list(uploads_dir.iterdir()) == []


def test_unreachable_redis_fails_fast(metadata_file: Path, uploads_dir: Path) -> None:
    environment = {"PATH": os.environ["PATH"]} | REQUIRED_VARIABLES
    environment |= {"REDIS_URL": UNREACHABLE_REDIS_URL, "UPLOADS_DIR": str(uploads_dir)}
    started_at = time.monotonic()

    result = subprocess.run(  # noqa: S603 - our own interpreter and fixed arguments
        [sys.executable, "-m", "hrcheck.worker.queue_ingest", HANDBOOK_PDF, metadata_file],
        env=environment,
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
        check=False,
    )

    assert time.monotonic() - started_at < FAIL_FAST_SECONDS
    assert result.returncode == FAILURE_EXIT_CODE, result.stderr
    assert result.stderr.endswith("could not reach the job queue\n")
    assert list(uploads_dir.iterdir()) == []


@pytest.mark.usefixtures("ingest_task")
def test_queued_log_line_carries_ids_but_no_paths(metadata_file: Path, uploads_dir: Path) -> None:
    with capture_logs() as events:
        queued = queue_document(HANDBOOK_PDF, metadata_file, uploads_dir)

    assert events == [
        {
            "event": "ingest queued",
            "log_level": "info",
            "upload_id": queued.upload_id,
            "task_id": QUEUED_TASK_ID,
            "policy_name": "Leave policy",
            "version": "v1",
        }
    ]
    assert str(HANDBOOK_PDF) not in str(events)


@pytest.mark.parametrize(
    "failure",
    [ValueError("cannot encode"), KeyboardInterrupt()],
    ids=["an unexpected error", "Ctrl+C"],
)
def test_any_queuing_failure_removes_the_stored_file(
    ingest_task: FakeIngestTask, metadata_file: Path, uploads_dir: Path, failure: BaseException
) -> None:
    ingest_task.failure = failure

    with pytest.raises(type(failure)):
        queue_document(HANDBOOK_PDF, metadata_file, uploads_dir)

    assert list(uploads_dir.iterdir()) == []


@pytest.mark.usefixtures("ingest_task")
def test_failed_copy_leaves_no_partial_file(
    monkeypatch: pytest.MonkeyPatch, metadata_file: Path, uploads_dir: Path
) -> None:
    def fail_midway(_source: object, target: BinaryIO) -> None:
        target.write(b"%PDF-1.7 half")
        raise OSError(errno.ENOSPC, "no space left on device")

    monkeypatch.setattr("hrcheck.worker.queue_ingest.shutil.copyfileobj", fail_midway)

    with pytest.raises(OSError, match="no space left"):
        queue_document(HANDBOOK_PDF, metadata_file, uploads_dir)

    assert list(uploads_dir.iterdir()) == []
