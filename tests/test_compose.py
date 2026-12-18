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


def test_only_the_api_publishes_a_port_on_loopback(services: dict[str, dict]) -> None:
    # STACK.md §4: one published port, reachable from this machine only.
    publishing = [name for name, service in services.items() if service.get("ports")]
    assert publishing == ["api"]
    assert services["api"]["ports"] == [
        {
            "mode": "ingress",
            "host_ip": "127.0.0.1",
            "target": 8000,
            "published": "8000",
            "protocol": "tcp",
        }
    ]


def test_api_starts_after_its_dependencies(services: dict[str, dict]) -> None:
    api = services["api"]

    assert api["image"] == "hrcheck:dev"
    assert api["command"] == ["python", "-m", "hrcheck.api"]
    assert api["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    for dependency in ("postgres", "embed", "rerank", "ollama"):
        assert api["depends_on"][dependency]["condition"] == "service_healthy"
    assert api["restart"] == "unless-stopped"
    two_gigabytes = str(2 * 1024**3)  # Compose renders the 2g limit in bytes
    assert api["deploy"]["resources"]["limits"]["memory"] == two_gigabytes


def test_ollama_keeps_the_answer_model_loaded_and_warm(services: dict[str, dict]) -> None:
    # A cold load (~25 s) plus the GPU's first-use kernel compile (~50 s) can pass the 60 s
    # answer budget, so both happen before the service is healthy, and neither is undone later.
    ollama = services["ollama"]
    startup_script = ollama["entrypoint"][-1]
    health_check = ollama["healthcheck"]["test"][-1]

    assert ollama["environment"]["OLLAMA_KEEP_ALIVE"] == "-1"
    assert 'ollama run --think=false "$$ANSWER_MODEL"' in startup_script
    assert "touch /tmp/answer-model-warm" in startup_script
    assert "test -f /tmp/answer-model-warm" in health_check
    assert "ollama ps" in health_check
    mounts = {(volume["source"], volume["target"]) for volume in ollama["volumes"]}
    assert ("ollama-gpu-cache", "/root/.nv") in mounts


def test_splitter_counts_tokens_with_the_embedding_model(services: dict[str, dict]) -> None:
    # Section sizes are only right if they are counted the way the embed service reads them.
    assert services["embed"]["command"] == ["--model-id", TOKENIZER_MODEL]


def test_worker_starts_after_migrate_and_keeps_uploads(services: dict[str, dict]) -> None:
    worker = services["worker"]

    assert worker["image"] == "hrcheck:dev"
    assert worker["command"] == [
        "celery",
        "-A",
        "hrcheck.worker.celery_app",
        "worker",
        "--concurrency=1",
    ]
    assert worker["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert worker["depends_on"]["redis"]["condition"] == "service_healthy"
    assert worker["depends_on"]["embed"]["condition"] == "service_healthy"
    mounts = {(volume["source"], volume["target"]) for volume in worker["volumes"]}
    assert mounts == {("uploads", "/uploads"), ("worker-models", "/home/app/.cache/huggingface")}
    assert "ports" not in worker
    assert worker["restart"] == "unless-stopped"
    four_gigabytes = str(4 * 1024**3)  # Compose renders the 4g limit in bytes
    assert worker["deploy"]["resources"]["limits"]["memory"] == four_gigabytes


def test_every_long_running_service_reports_its_health(services: dict[str, dict]) -> None:
    # `make up` waits on these: a service without a health check counts as up the moment it starts.
    one_shot = {name for name, service in services.items() if service.get("restart") == "no"}
    unchecked = [
        name
        for name, service in services.items()
        if name not in one_shot and "healthcheck" not in service
    ]
    assert one_shot == {"migrate"}
    assert unchecked == []
