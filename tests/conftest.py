"""One migrated pgvector Postgres per test run, and connections rolled back after each test."""

import os
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine
from sqlalchemy.orm import Session
from testcontainers.community.postgres import PostgresContainer

if TYPE_CHECKING:
    from collections.abc import Iterator

POSTGRES_IMAGE = "pgvector/pgvector:1.0.0-pg18"  # same as compose.yaml
PYPROJECT = Path(__file__).parents[1] / "pyproject.toml"

# Stack rule: native Docker Engine, never Docker Desktop. testcontainers ignores DOCKER_CONTEXT
# and follows the current docker context, which may be Docker Desktop; DOCKER_HOST wins over it.
# An explicit DOCKER_HOST (a remote engine) is kept.
os.environ.setdefault("DOCKER_HOST", "unix:///var/run/docker.sock")


@pytest.fixture(scope="session")
def postgres() -> Iterator[PostgresContainer]:
    """Shared by every test: starting a container per module cost ~2.5 s each."""
    # Pinned: testcontainers otherwise takes POSTGRES_USER and POSTGRES_DB from the shell env.
    with PostgresContainer(
        POSTGRES_IMAGE, username="test", dbname="test", driver="psycopg"
    ) as container:
        yield container


@pytest.fixture(scope="session")
def engine(postgres: PostgresContainer) -> Iterator[Engine]:
    engine = create_engine(postgres.get_connection_url())
    with engine.begin() as connection:
        command.upgrade(_alembic_config_for(connection), "head")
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


@pytest.fixture
def alembic_config(connection: Connection) -> Config:
    return _alembic_config_for(connection)


def _alembic_config_for(connection: Connection) -> Config:
    config = Config(toml_file=PYPROJECT)
    config.attributes["connection"] = connection
    return config
