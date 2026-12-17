"""The `ingest_document` job: one uploaded policy file parsed, split, embedded and stored.

Bad input and failures that would repeat fail the job at once. Only an embed service or
database outage is retried, with growing waits. Logs carry the upload ID and the policy's name
and version, never section text, vectors or file paths.
"""

import re
import time
from contextlib import contextmanager
from functools import cache
from typing import TYPE_CHECKING

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from pydantic import ValidationError
from sqlalchemy import Engine, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from hrcheck.document_metadata import DocumentMetadata
from hrcheck.embedding import EmbeddingClient, EmbeddingUnavailableError, Vector
from hrcheck.ingestion.content_guard import reject_forbidden_content
from hrcheck.ingestion.parsing import parse_document
from hrcheck.ingestion.splitting import split_into_sections
from hrcheck.settings import Settings
from hrcheck.storage.chunk_repository import save_document
from hrcheck.storage.database import database_url
from hrcheck.worker.celery_app import app

if TYPE_CHECKING:
    from collections.abc import Generator, Sequence
    from pathlib import Path

    from celery import Task

    from hrcheck.ingestion.splitting import Section

# The public contract: producers that may not import this module queue the job by name.
INGEST_DOCUMENT_TASK_NAME = "hrcheck.ingest_document"
MAX_RETRIES = 3
# Doubled before each later retry (60, 120, 240 s); Celery waits a random time up to each.
FIRST_RETRY_DELAY_SECONDS = 60
# The soft limit raises inside the job; the hard limit kills the worker process.
SOFT_TIME_LIMIT_SECONDS = 25 * 60
HARD_TIME_LIMIT_SECONDS = 30 * 60
# Upload IDs are generated, never a file name, so a path or a person's name cannot get in.
UPLOAD_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]+")

logger = structlog.get_logger(__name__)


@app.task(
    name=INGEST_DOCUMENT_TASK_NAME,
    autoretry_for=(EmbeddingUnavailableError, OperationalError),
    max_retries=MAX_RETRIES,
    retry_backoff=FIRST_RETRY_DELAY_SECONDS,
    retry_jitter=True,
    soft_time_limit=SOFT_TIME_LIMIT_SECONDS,
    time_limit=HARD_TIME_LIMIT_SECONDS,
    acks_late=True,
    ignore_result=True,
    bind=True,
)
def ingest_document(self: Task, upload_id: str, metadata: object) -> int:
    """Store the uploaded file `upload_id` as the policy version `metadata` describes.

    `metadata` is a `DocumentMetadata` dumped as JSON. Returns the stored document's id.
    """
    uploads_dir = Settings.settings_cached().uploads_dir
    # The task ID ties these lines to Celery's own retry and failure lines.
    with structlog.contextvars.bound_contextvars(task_id=self.request.id):
        with _logging_rejections_and_timeouts():
            upload_path = _upload_path(upload_id, uploads_dir)
        # Bound only once checked: an invalid ID could hold anything, and is never logged.
        with (
            structlog.contextvars.bound_contextvars(upload_id=upload_id),
            _logging_rejections_and_timeouts(),
        ):
            return _ingest(upload_path, metadata)


@cache
def database_engine() -> Engine:
    """The worker process's engine, built on first use, so never shared across a fork."""
    # Hidden parameters: a failed insert would otherwise log chunk text and vectors.
    # Pre-ping: jobs are rare, so a pooled connection may have died while idle.
    return create_engine(
        database_url(Settings.settings_cached()), hide_parameters=True, pool_pre_ping=True
    )


@contextmanager
def _logging_rejections_and_timeouts() -> Generator[None]:
    # Retryable and unexpected errors pass untouched: to the retry, or to Celery's failure log.
    try:
        yield
    except (ValueError, FileNotFoundError) as rejection:
        logger.warning("ingest rejected", error=type(rejection).__name__, reason=str(rejection))
        raise
    except SoftTimeLimitExceeded:
        logger.error("ingest timed out")  # noqa: TRY400 - Celery logs the failure with its traceback
        raise


def _upload_path(upload_id: str, uploads_dir: Path) -> Path:
    is_valid_upload_id = UPLOAD_ID_PATTERN.fullmatch(upload_id) is not None
    if not is_valid_upload_id:
        message = "upload id may only contain letters, digits, - and _"
        raise ValueError(message)
    return uploads_dir / upload_id


def _ingest(upload_path: Path, metadata: object) -> int:
    _require_uploaded_file(upload_path)
    document_metadata = _validated_metadata(metadata)
    policy_logger = logger.bind(
        policy_name=document_metadata.policy_name, version=document_metadata.version
    )
    policy_logger.info("ingest started")

    started_at = time.monotonic()
    document = parse_document(upload_path)
    # Before splitting, so a record about people is never embedded or stored.
    reject_forbidden_content(document)
    sections = split_into_sections(document)
    embeddings = _embed(sections)
    with Session(database_engine()) as session:
        document_id = save_document(session, document_metadata, sections, embeddings)

    policy_logger.info(
        "ingest finished",
        document_id=document_id,
        section_count=len(sections),
        duration_seconds=time.monotonic() - started_at,
    )
    return document_id


def _require_uploaded_file(upload_path: Path) -> None:
    if not upload_path.is_file():
        # Neither the path nor the ID: the log line already carries the ID.
        message = "no uploaded file for this upload id"
        raise FileNotFoundError(message)


def _validated_metadata(metadata: object) -> DocumentMetadata:
    try:
        return DocumentMetadata.model_validate(metadata)
    except ValidationError as error:
        # Field locations only: pydantic's message repeats the invalid values.
        failures = error.errors(include_input=False, include_url=False)
        fields = ", ".join(_field_location(failure["loc"]) for failure in failures)
        message = f"invalid metadata: {fields}"
        raise ValueError(message) from None


def _field_location(location: tuple[int | str, ...]) -> str:
    # An empty location means the payload as a whole, such as a string instead of an object.
    return ".".join(str(part) for part in location) or "(whole payload)"


def _embed(sections: Sequence[Section]) -> list[Vector]:
    with EmbeddingClient.from_settings(Settings.settings_cached()) as client:
        return client.embed([section.text for section in sections])
