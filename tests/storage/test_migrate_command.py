"""The `migrate` service's command, run as the container runs it: the Alembic CLI, configured only
through environment variables, from a directory holding `pyproject.toml` but no `src/`."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer

if TYPE_CHECKING:
    from collections.abc import Iterator

POSTGRES_IMAGE = "pgvector/pgvector:1.0.0-pg18"  # same as compose.yaml
PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"
# Pinned: testcontainers otherwise takes POSTGRES_USER and POSTGRES_DB from the shell environment.
USERNAME = "test"
DATABASE = "test"
PASSWORD = "migrate-test-p@ss"
MIGRATE_COMMAND = [sys.executable, "-m", "alembic", "upgrade", "head"]


@pytest.fixture(scope="module")
def postgres() -> Iterator[PostgresContainer]:
    with PostgresContainer(
        POSTGRES_IMAGE, username=USERNAME, password=PASSWORD, dbname=DATABASE, driver="psycopg"
    ) as container:
        yield container


@pytest.fixture
def image_layout(tmp_path: Path) -> Path:
    """A working directory like the image's `/app`: the project config, no source tree."""
    shutil.copy(PYPROJECT, tmp_path)
    return tmp_path


def run_migrate(
    working_directory: Path, postgres_host: str, postgres_port: int = 5432
) -> subprocess.CompletedProcess[str]:
    environment = {
        "PATH": os.environ["PATH"],
        "POSTGRES_HOST": postgres_host,
        # Settings has no port (Compose always uses 5432); libpq reads PGPORT when the URL has none.
        "PGPORT": str(postgres_port),
        "POSTGRES_USER": USERNAME,
        "POSTGRES_DB": DATABASE,
        "POSTGRES_PASSWORD": PASSWORD,
        "ANSWER_MODEL": "qwen3.5:9b",
    }
    return subprocess.run(  # noqa: S603  # fixed command, no shell
        MIGRATE_COMMAND,
        cwd=working_directory,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def test_upgrades_database_to_head(postgres: PostgresContainer, image_layout: Path) -> None:
    host = postgres.get_container_host_ip()
    port = int(postgres.get_exposed_port(5432))

    result = run_migrate(image_layout, host, port)

    assert result.returncode == 0, result.stderr
    head = ScriptDirectory.from_config(Config(toml_file=PYPROJECT)).get_current_head()
    with create_engine(postgres.get_connection_url()).connect() as connection:
        applied = connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert applied == head


def test_failure_exits_non_zero_without_showing_the_password(image_layout: Path) -> None:
    result = run_migrate(image_layout, "postgres.invalid")

    assert result.returncode != 0
    assert "migration failed" in result.stderr
    assert PASSWORD not in result.stdout + result.stderr
