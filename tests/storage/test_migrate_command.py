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
from sqlalchemy import URL, create_engine, make_url, text

if TYPE_CHECKING:
    from collections.abc import Iterator

    from testcontainers.community.postgres import PostgresContainer

PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"
# Its own empty database and owner in the shared container, so the run's migrated one is untouched.
USERNAME = "migrator"
DATABASE = "migrate_test"
PASSWORD = "migrate-test-p@ss"  # a URL-special character, so the command must escape it
MIGRATE_COMMAND = [sys.executable, "-m", "alembic", "upgrade", "head"]


@pytest.fixture(scope="module")
def empty_database(postgres: PostgresContainer) -> Iterator[URL]:
    """An empty database owned by `USERNAME`; yields the superuser's URL to it."""
    superuser = create_engine(postgres.get_connection_url(), isolation_level="AUTOCOMMIT")
    with superuser.connect() as connection:
        # SUPERUSER, as in the Compose stack, where the migration creates the vector extension.
        connection.execute(text(f"CREATE ROLE {USERNAME} LOGIN SUPERUSER PASSWORD '{PASSWORD}'"))
        connection.execute(text(f"CREATE DATABASE {DATABASE} OWNER {USERNAME}"))
    yield make_url(postgres.get_connection_url()).set(database=DATABASE)
    with superuser.connect() as connection:
        connection.execute(text(f"DROP DATABASE {DATABASE} WITH (FORCE)"))
        connection.execute(text(f"DROP ROLE {USERNAME}"))
    superuser.dispose()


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


def test_upgrades_database_to_head(empty_database: URL, image_layout: Path) -> None:
    result = run_migrate(image_layout, str(empty_database.host), int(empty_database.port or 5432))

    assert result.returncode == 0, result.stderr
    head = ScriptDirectory.from_config(Config(toml_file=PYPROJECT)).get_current_head()
    with create_engine(empty_database).connect() as connection:
        applied = connection.scalar(text("SELECT version_num FROM alembic_version"))
    assert applied == head


def test_failure_exits_non_zero_without_showing_the_password(image_layout: Path) -> None:
    result = run_migrate(image_layout, "postgres.invalid")

    assert result.returncode != 0
    assert "migration failed" in result.stderr
    assert PASSWORD not in result.stdout + result.stderr
