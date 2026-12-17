from typing import TYPE_CHECKING

import pytest
from alembic import command
from sqlalchemy import Connection, func, inspect, select, text
from sqlalchemy.exc import DataError, IntegrityError

from hrcheck.storage.models import EMBEDDING_DIMENSIONS, Chunk, Document

if TYPE_CHECKING:
    from alembic.config import Config
    from sqlalchemy.orm import Session

BEFORE_NULLABLE_PAGES = "867d6895b9e4"  # the documents-and-chunks revision
BEFORE_NAME_ONLY = "1fb3fa97a70b"  # the nullable-pages revision


def leave_policy(**overrides: object) -> Document:
    return Document(**({"policy_name": "Leave policy"} | overrides))


def annual_leave_chunk(**overrides: object) -> Chunk:
    fields = {
        "position": 0,
        "section_path": ["Leave", "Annual leave"],
        "page_start": 3,
        "page_end": 4,
        "text": "Employees get 22 days of annual leave.",
        "embedding": [0.1] * EMBEDDING_DIMENSIONS,
    } | overrides
    return Chunk(**fields)


def test_models_match_migration(alembic_config: Config) -> None:
    command.check(alembic_config)


def test_search_indexes_use_cosine_hnsw_and_gin(connection: Connection) -> None:
    # `alembic check` does not compare index methods or operator classes, so check them here.
    index_definitions = connection.scalars(
        text("SELECT indexdef FROM pg_indexes WHERE tablename = 'chunks'")
    ).all()
    assert any("USING hnsw (embedding vector_cosine_ops)" in d for d in index_definitions)
    assert any("USING gin (search_vector)" in d for d in index_definitions)


def test_upgrade_is_idempotent(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")


def test_chunk_round_trips(session: Session) -> None:
    document = leave_policy(chunks=[annual_leave_chunk()])
    session.add(document)
    session.flush()
    session.expire_all()

    chunk = session.scalars(select(Chunk)).one()
    assert chunk.section_path == ["Leave", "Annual leave"]
    assert len(chunk.embedding) == EMBEDDING_DIMENSIONS
    matches_annual_leave = Chunk.search_vector.op("@@")(
        func.plainto_tsquery("english", "annual leave")
    )
    assert session.scalars(select(Chunk).where(matches_annual_leave)).one() == chunk


def test_same_policy_name_twice_is_rejected(session: Session) -> None:
    session.add(leave_policy())
    session.flush()
    session.add(leave_policy())

    with pytest.raises(IntegrityError):
        session.flush()


def test_deleting_document_deletes_chunks(session: Session) -> None:
    document = leave_policy(chunks=[annual_leave_chunk()])
    session.add(document)
    session.flush()

    session.delete(document)
    session.flush()

    assert session.scalar(select(func.count()).select_from(Chunk)) == 0


def test_page_end_before_page_start_is_rejected(session: Session) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=5, page_end=4)]))

    with pytest.raises(IntegrityError):
        session.flush()


def test_page_zero_is_rejected(session: Session) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=0, page_end=0)]))

    with pytest.raises(IntegrityError):
        session.flush()


def test_chunk_without_pages_is_accepted(session: Session) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=None, page_end=None)]))
    session.flush()
    session.expire_all()

    chunk = session.scalars(select(Chunk)).one()
    assert (chunk.page_start, chunk.page_end) == (None, None)


@pytest.mark.parametrize(("page_start", "page_end"), [(None, 4), (3, None)])
def test_chunk_with_only_one_page_is_rejected(
    session: Session, page_start: int | None, page_end: int | None
) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=page_start, page_end=page_end)]))

    with pytest.raises(IntegrityError):
        session.flush()


def test_wrong_embedding_length_is_rejected(session: Session) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(embedding=[0.1] * 768)]))

    with pytest.raises(DataError):
        session.flush()


def test_chunk_needs_existing_document(session: Session) -> None:
    session.add(annual_leave_chunk(document_id=999_999))

    with pytest.raises(IntegrityError):
        session.flush()


def test_downgrading_past_nullable_pages_requires_pages_again(
    alembic_config: Config, session: Session
) -> None:
    command.downgrade(alembic_config, BEFORE_NULLABLE_PAGES)
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=None, page_end=None)]))

    with pytest.raises(IntegrityError):
        session.flush()
    command.upgrade(alembic_config, "head")


def test_upgrade_to_name_only_keeps_the_latest_version_of_each_policy(
    alembic_config: Config, connection: Connection
) -> None:
    command.downgrade(alembic_config, BEFORE_NAME_ONLY)
    connection.execute(
        text(
            "INSERT INTO documents (policy_name, version, effective_date, country,"
            " employee_groups, ingested_at) VALUES"
            " ('Leave policy', 'v1', '2026-01-01', 'AE', '{everyone}', '2026-01-01'),"
            " ('Leave policy', 'v2', '2026-03-01', 'AE', '{everyone}', '2026-03-01')"
        )
    )

    command.upgrade(alembic_config, "head")

    assert connection.scalars(text("SELECT policy_name FROM documents")).all() == ["Leave policy"]
    assert connection.scalar(text("SELECT ingested_at::date FROM documents")).isoformat() == (
        "2026-03-01"
    )


def test_downgrade_removes_tables(connection: Connection, alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")

    table_names = inspect(connection).get_table_names()
    assert "documents" not in table_names
    assert "chunks" not in table_names
