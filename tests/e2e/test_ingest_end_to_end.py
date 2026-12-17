"""The fixture handbook through `make ingest`, the real worker, embed service and Postgres.

Run with `make test-e2e` once `make up` has the stack running. The test document gets a policy
name unique to the run, and is deleted afterwards, but only once its job has ended: deleting
earlier would let a still-running job store it in the real database after cleanup.
"""

import json
import os
import subprocess
import time
import uuid
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Iterator

pytestmark = pytest.mark.e2e

REPO_ROOT = Path(__file__).parents[2]
HANDBOOK_PDF = REPO_ROOT / "tests" / "fixtures" / "handbook.pdf"
DOCKER_ENVIRONMENT = os.environ | {"DOCKER_CONTEXT": "default"}  # stack rule: native Docker Engine
REQUIRED_SERVICES = {"postgres", "redis", "embed", "worker"}
# The task's 30-minute hard limit plus its retry waits (60 + 120 + 240 s, rounded up).
JOB_END_TIMEOUT_SECONDS = 45 * 60
POLL_INTERVAL_SECONDS = 10
# What the worker (or Celery, for an unexpected error) logs when a job ends.
JOB_END_MARKERS = ("ingest finished", "ingest rejected", "ingest timed out", "raised unexpected")
ANNUAL_LEAVE_PATH = '{"3 Leave","3.1 Annual leave"}'  # as psql prints a text array


@dataclass
class QueuedHandbook:
    policy_name: str
    upload_id: str
    task_id: str

    @cached_property
    def job_end_line(self) -> str | None:
        """The worker's last line for this job; waits for it on first use, None on timeout."""
        return _wait_for_job_end_line(self.task_id)


@pytest.fixture(scope="module", autouse=True)
def running_stack() -> None:
    try:
        running = _compose("ps", "--status", "running", "--services").stdout.split()
    except subprocess.CalledProcessError as error:
        pytest.fail(f"docker compose failed ({error.stderr.strip()}): start Docker, then make up")
    missing = REQUIRED_SERVICES - set(running)
    if missing:
        pytest.fail(f"stack not up ({', '.join(sorted(missing))} not running): run make up first")


@pytest.fixture
def queued_handbook(tmp_path: Path) -> Iterator[QueuedHandbook]:
    policy_name = f"E2E handbook {uuid.uuid4().hex}"
    metadata_file = tmp_path / "metadata.json"
    metadata_file.write_text(json.dumps(_handbook_metadata(policy_name)))
    metadata_file.chmod(0o644)  # the container's app user (uid 1000) reads the mounted file

    queued = _make_ingest(policy_name, metadata_file)
    yield queued

    if queued.job_end_line is None:
        still_running = f"job {queued.task_id} still running"
        pytest.fail(f"{still_running}; delete policy {policy_name!r} by hand once it ends")
    # The file first: a failing DELETE must not leave the upload behind too.
    _compose("exec", "-T", "worker", "rm", "-f", f"/uploads/{queued.upload_id}")
    _run_sql("DELETE FROM documents WHERE policy_name = :'policy'", policy_name)


def test_fixture_handbook_is_ingested_end_to_end(queued_handbook: QueuedHandbook) -> None:
    end_line = queued_handbook.job_end_line

    assert end_line is not None, "the job did not end in time"
    assert "ingest finished" in end_line, end_line
    policy_name = queued_handbook.policy_name
    chunk_count = _run_sql(
        "SELECT count(*) FROM chunks JOIN documents ON documents.id = chunks.document_id"
        " WHERE policy_name = :'policy'",
        policy_name,
    )
    section_paths = _run_sql(
        "SELECT section_path FROM chunks JOIN documents ON documents.id = chunks.document_id"
        " WHERE policy_name = :'policy'",
        policy_name,
    ).splitlines()
    assert int(chunk_count) > 0
    assert ANNUAL_LEAVE_PATH in section_paths


def _handbook_metadata(policy_name: str) -> dict[str, object]:
    return {
        "policy_name": policy_name,
        "version": "2026-01",
        "effective_date": "2026-01-01",
        "country": "AE",
        "employee_groups": ["everyone"],
    }


def _make_ingest(policy_name: str, metadata_file: Path) -> QueuedHandbook:
    make_ingest = ["make", "--no-print-directory", "ingest", f"FILE={HANDBOOK_PDF}"]
    make_ingest.append(f"METADATA={metadata_file}")
    result = subprocess.run(  # noqa: S603 - fixed arguments from this test
        make_ingest,
        cwd=REPO_ROOT,
        env=DOCKER_ENVIRONMENT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    ids_lines = [line for line in result.stdout.splitlines() if line.startswith("upload_id=")]
    if not ids_lines:
        # Queued, but untraceable: say what to clean up rather than fail silently.
        no_ids = f"make ingest printed no IDs; delete policy {policy_name!r} by hand"
        pytest.fail(f"{no_ids}:\n{result.stdout}")
    ids_line = ids_lines[0]
    ids = dict(field.split("=", 1) for field in ids_line.split())
    return QueuedHandbook(policy_name, ids["upload_id"], ids["task_id"])


def _wait_for_job_end_line(task_id: str) -> str | None:
    deadline = time.monotonic() + JOB_END_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        end_line = _job_end_line(task_id)
        if end_line is not None:
            return end_line
        time.sleep(POLL_INTERVAL_SECONDS)
    return None


def _job_end_line(task_id: str) -> str | None:
    worker_log = _compose("logs", "--no-log-prefix", "worker").stdout
    for line in worker_log.splitlines():
        is_job_end = task_id in line and any(marker in line for marker in JOB_END_MARKERS)
        if is_job_end:
            return line
    return None


def _run_sql(statement: str, policy_name: str) -> str:
    # The name goes in as a psql variable, quoted by psql, never formatted into the SQL.
    psql = 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -v ON_ERROR_STOP=1 -v policy="$1"'
    command = ["exec", "-T", "postgres", "sh", "-c", psql, "psql", policy_name]
    return _compose(*command, stdin=f"{statement};\n").stdout.strip()


def _compose(*arguments: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed arguments from this test
        ["docker", "compose", *arguments],  # noqa: S607 - docker from PATH
        cwd=REPO_ROOT,
        env=DOCKER_ENVIRONMENT,
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    )
