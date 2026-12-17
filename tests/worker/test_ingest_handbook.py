import shutil
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from hrcheck.document_metadata import DocumentMetadata, EmployeeGroup
from hrcheck.storage.models import EMBEDDING_DIMENSIONS, Chunk, Document

# The module, not the task: pytest reads module globals while collecting, and reading the lazy
# task configures the app before the fixtures have set the environment.
from hrcheck.worker import tasks

if TYPE_CHECKING:
    from conftest import FakeEmbeddingClient

HANDBOOK_PDF = Path(__file__).parents[1] / "fixtures" / "handbook.pdf"
HANDBOOK_UPLOAD_ID = "handbook-upload"
HANDBOOK_METADATA = DocumentMetadata(
    policy_name="Employee handbook",
    version="2026-01",
    effective_date=date(2026, 1, 1),
    country="AE",
    employee_groups=frozenset({EmployeeGroup.EVERYONE}),
).model_dump(mode="json")
ANNUAL_LEAVE_PATH = ["3 Leave", "3.1 Annual leave"]
LEAVE_CHAPTER_PAGE = 3  # where make_handbook.py starts the leave chapter


@pytest.fixture
def handbook_upload(monkeypatch: pytest.MonkeyPatch, uploads_dir: Path, engine: Engine) -> None:
    shutil.copyfile(HANDBOOK_PDF, uploads_dir / HANDBOOK_UPLOAD_ID)
    monkeypatch.setattr("hrcheck.worker.tasks.database_engine", lambda: engine)


def chunks_of(engine: Engine, document_id: int) -> list[Chunk]:
    in_reading_order = (
        select(Chunk).where(Chunk.document_id == document_id).order_by(Chunk.position)
    )
    with Session(engine) as session:
        return list(session.scalars(in_reading_order))


def count_documents(engine: Engine, policy_name: str, version: str) -> int:
    same_version = (
        select(func.count())
        .select_from(Document)
        .where(Document.policy_name == policy_name, Document.version == version)
    )
    with Session(engine) as session:
        return session.scalar(same_version) or 0


@pytest.mark.usefixtures("handbook_upload")
def test_handbook_is_stored_with_its_sections(
    engine: Engine, fake_embedding: type[FakeEmbeddingClient]
) -> None:
    result = tasks.ingest_document.apply(args=(HANDBOOK_UPLOAD_ID, HANDBOOK_METADATA))

    assert result.successful()
    with Session(engine) as session:
        document = session.get_one(Document, result.result)
        assert document.policy_name == HANDBOOK_METADATA["policy_name"]
    chunks = chunks_of(engine, result.result)
    # What was embedded is what was stored, in the same order.
    assert [chunk.text for chunk in chunks] == fake_embedding.embedded_texts
    annual_leave = next(chunk for chunk in chunks if chunk.section_path == ANNUAL_LEAVE_PATH)
    assert annual_leave.page_start == LEAVE_CHAPTER_PAGE
    assert all(len(chunk.embedding) == EMBEDDING_DIMENSIONS for chunk in chunks)


@pytest.mark.usefixtures("handbook_upload", "fake_embedding")
def test_running_the_same_job_twice_keeps_one_copy(engine: Engine) -> None:
    # Its own version, so the first test's stored copy does not count.
    metadata = HANDBOOK_METADATA | {"version": "2026-02"}

    first_run = tasks.ingest_document.apply(args=(HANDBOOK_UPLOAD_ID, metadata))
    chunk_count_after_first_run = len(chunks_of(engine, first_run.result))
    second_run = tasks.ingest_document.apply(args=(HANDBOOK_UPLOAD_ID, metadata))

    assert second_run.result == first_run.result
    assert count_documents(engine, metadata["policy_name"], metadata["version"]) == 1
    assert len(chunks_of(engine, second_run.result)) == chunk_count_after_first_run
