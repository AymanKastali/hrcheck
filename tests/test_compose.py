"""Rules for compose.yaml that `docker compose config --quiet` (pre-commit) does not check."""

import json
import os
import subprocess
from pathlib import Path

import pytest

from hrcheck.ingestion.splitting import TOKENIZER_MODEL

REPO_ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def services() -> dict[str, dict]:
    result = subprocess.run(
        ["docker", "compose", "--env-file", ".env.example", "config", "--format", "json"],  # noqa: S607
        cwd=REPO_ROOT,
        env=os.environ | {"DOCKER_CONTEXT": "default"},  # stack rule: native Docker Engine
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(result.stdout)["services"]


def test_migrate_upgrades_once_after_postgres_is_healthy(services: dict[str, dict]) -> None:
    migrate = services["migrate"]

    assert migrate["command"] == ["alembic", "upgrade", "head"]
    assert migrate["depends_on"]["postgres"]["condition"] == "service_healthy"
    assert migrate["restart"] == "no"


def test_no_service_publishes_a_host_port(services: dict[str, dict]) -> None:
    # STACK.md §4: only the api (4.7) gets a port, bound to 127.0.0.1; until then, none.
    publishing = [name for name, service in services.items() if service.get("ports")]
    assert publishing == []


def test_splitter_counts_tokens_with_the_embedding_model(services: dict[str, dict]) -> None:
    # Section sizes are only right if they are counted the way the embed service reads them.
    assert services["embed"]["command"] == ["--model-id", TOKENIZER_MODEL]
