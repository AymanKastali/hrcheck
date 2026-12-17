"""Queues one policy document for ingestion.

Run as `python -m hrcheck.worker.queue_ingest DOCUMENT METADATA`.

`make ingest` runs it in a one-off worker container, with both files mounted read-only. Bad input
is rejected before anything is stored, and a failed run leaves nothing in the uploads directory.
"""

import argparse
import os
import shutil
import sys
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, NamedTuple

import structlog
from kombu.exceptions import OperationalError
from pydantic import ValidationError

from hrcheck.document_metadata import DocumentMetadata, invalid_metadata_message
from hrcheck.ingestion.parsing import MAX_FILE_BYTES
from hrcheck.logging_setup import configure_logging
from hrcheck.settings import Settings
from hrcheck.worker.tasks import ingest_document

if TYPE_CHECKING:
    from collections.abc import Sequence

FAILURE_EXIT_CODE = 1
FOLLOW_UP_HINT = "follow the job with: docker compose logs -f worker (search for these IDs)"
# Holds a '.', which the task's upload ID pattern rejects, so a half-copied file is never ingested.
PARTIAL_UPLOAD_SUFFIX = ".partial"

logger = structlog.get_logger(__name__)


class QueueIngestError(Exception):
    """An expected failure; the message is the one line the operator sees."""


class QueuedIngest(NamedTuple):
    upload_id: str
    task_id: str


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parse_arguments(argv)
    settings = Settings.settings_cached()
    configure_logging(settings.log_level, settings.log_format)
    try:
        queued = queue_document(arguments.document, arguments.metadata)
    except QueueIngestError as error:
        sys.stderr.write(f"{error}\n")
        return FAILURE_EXIT_CODE
    sys.stdout.write(f"upload_id={queued.upload_id} task_id={queued.task_id}\n{FOLLOW_UP_HINT}\n")
    return 0


def queue_document(document: Path, metadata_file: Path) -> QueuedIngest:
    """Store `document` under a new upload ID and queue its ingestion as `metadata_file` describes.

    Raises `QueueIngestError` on bad input or an unreachable queue, leaving nothing stored.
    """
    metadata = _read_metadata(metadata_file)
    uploads_dir = Settings.settings_cached().uploads_dir
    with _open_document(document) as source:
        upload_id = _store_upload(source, uploads_dir)
    task_id = _queue_or_discard(upload_id, metadata, uploads_dir)
    logger.info(
        "ingest queued",
        upload_id=upload_id,
        task_id=task_id,
        policy_name=metadata.policy_name,
        version=metadata.version,
    )
    return QueuedIngest(upload_id, task_id)


def _parse_arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Queue a policy document for ingestion.")
    parser.add_argument("document", type=Path, help="the policy file, a text PDF or a DOCX")
    parser.add_argument("metadata", type=Path, help="a JSON file with the document's metadata")
    return parser.parse_args(argv)


def _read_metadata(metadata_file: Path) -> DocumentMetadata:
    try:
        metadata_json = metadata_file.read_bytes()
    except OSError:
        message = "cannot read the metadata file"
        raise QueueIngestError(message) from None
    try:
        return DocumentMetadata.model_validate_json(metadata_json)
    except ValidationError as error:
        raise QueueIngestError(invalid_metadata_message(error)) from None


def _open_document(document: Path) -> BinaryIO:
    # Checked before opening: opening a pipe or a device could block or never end.
    if not document.is_file():
        message = "the document is missing or not a regular file"
        raise QueueIngestError(message)
    try:
        source = document.open("rb")
    except OSError:
        message = "cannot read the document"
        raise QueueIngestError(message) from None
    is_oversized = os.fstat(source.fileno()).st_size > MAX_FILE_BYTES
    if is_oversized:
        source.close()
        message = f"the document is over {MAX_FILE_BYTES} bytes"
        raise QueueIngestError(message)
    return source


def _store_upload(source: BinaryIO, uploads_dir: Path) -> str:
    upload_id = uuid.uuid4().hex
    partial_path = uploads_dir / f"{upload_id}{PARTIAL_UPLOAD_SUFFIX}"
    try:
        with partial_path.open("xb") as target:
            shutil.copyfileobj(source, target)
        partial_path.replace(uploads_dir / upload_id)
    finally:
        partial_path.unlink(missing_ok=True)
    return upload_id


def _queue_or_discard(upload_id: str, metadata: DocumentMetadata, uploads_dir: Path) -> str:
    # Celery's default publish retry gives up after about a second, so a down Redis fails fast.
    try:
        queued = ingest_document.apply_async(args=(upload_id, metadata.model_dump(mode="json")))
    except OperationalError:
        (uploads_dir / upload_id).unlink()
        message = "could not reach the job queue"
        raise QueueIngestError(message) from None
    return queued.id


if __name__ == "__main__":
    sys.exit(main())
