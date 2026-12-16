from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, func, inspect, select, text
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer

from hrcheck.storage.models import EMBEDDING_DIMENSIONS, Chunk, Document

if TYPE_CHECKING:
    from collections.abc import Iterator

POSTGRES_IMAGE = "pgvector/pgvector:1.0.0-pg18"  # same as compose.yaml
PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"


def alembic_config(connection: Connection) -> Config:
    config = Config(toml_file=PYPROJECT)
    config.attributes["connection"] = connection
    return config


@pytest.fixture(scope="module")
def engine() -> Iterator[Engine]:
    with PostgresContainer(POSTGRES_IMAGE, driver="psycopg") as postgres:
        engine = create_engine(postgres.get_connection_url())
        with engine.begin() as connection:
            command.upgrade(alembic_config(connection), "head")
        yield engine
        engine.dispose()


@pytest.fixture
def connection(engine: Engine) -> Iterator[Connection]:
    """A connection whose changes, schema ones included, are rolled back after the test."""
    with engine.connect() as connection:
        transaction = connection.begin()
        yield connection
        transaction.rollback()


@pytest.fixture
def session(connection: Connection) -> Iterator[Session]:
    # A savepoint per flush, so a test can go on after an IntegrityError.
    with Session(bind=connection, join_transaction_mode="create_savepoint") as session:
        yield session


def leave_policy(**overrides: object) -> Document:
    fields = {
        "policy_name": "Leave policy",
        "version": "v1",
        "effective_date": date(2026, 1, 1),
        "country": "AE",
        "employee_groups": ["everyone"],
    } | overrides
    return Document(**fields)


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


def test_models_match_migration(connection: Connection) -> None:
    command.check(alembic_config(connection))


def test_search_indexes_use_cosine_hnsw_and_gin(connection: Connection) -> None:
    # `alembic check` does not compare index methods or operator classes, so check them here.
    index_definitions = connection.scalars(
        text("SELECT indexdef FROM pg_indexes WHERE tablename = 'chunks'")
    ).all()
    assert any("USING hnsw (embedding vector_cosine_ops)" in d for d in index_definitions)
    assert any("USING gin (search_vector)" in d for d in index_definitions)


def test_upgrade_is_idempotent(connection: Connection) -> None:
    command.upgrade(alembic_config(connection), "head")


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


def test_same_policy_version_twice_is_rejected(session: Session) -> None:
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


def test_empty_employee_groups_is_rejected(session: Session) -> None:
    session.add(leave_policy(employee_groups=[]))

    with pytest.raises(IntegrityError):
        session.flush()


def test_page_end_before_page_start_is_rejected(session: Session) -> None:
    session.add(leave_policy(chunks=[annual_leave_chunk(page_start=5, page_end=4)]))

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


def test_downgrade_removes_tables(connection: Connection) -> None:
    command.downgrade(alembic_config(connection), "base")

    table_names = inspect(connection).get_table_names()
    assert "documents" not in table_names
    assert "chunks" not in table_names
