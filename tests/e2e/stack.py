"""Helpers for the end-to-end tests: Compose, psql and `make ingest` against the running stack."""

import os
import subprocess
import time
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parents[2]
HANDBOOK_PDF = REPO_ROOT / "tests" / "fixtures" / "handbook.pdf"
DOCKER_ENVIRONMENT = os.environ | {"DOCKER_CONTEXT": "default"}  # stack rule: native Docker Engine
# The task's 30-minute hard limit plus its retry waits (60 + 120 + 240 s, rounded up).
JOB_END_TIMEOUT_SECONDS = 45 * 60
POLL_INTERVAL_SECONDS = 10
# What the worker (or Celery, for an unexpected error) logs when a job ends.
JOB_END_MARKERS = ("ingest finished", "ingest rejected", "ingest timed out", "raised unexpected")


@dataclass
class QueuedHandbook:
    policy_name: str
    upload_id: str
    task_id: str

    @cached_property
    def job_end_line(self) -> str | None:
        """The worker's last line for this job; waits for it on first use, None on timeout."""
        return _wait_for_job_end_line(self.task_id)


def make_ingest(policy_name: str, metadata_file: Path) -> QueuedHandbook:
    """Queue the fixture handbook under `policy_name` with `make ingest`."""
    make_ingest_command = ["make", "--no-print-directory", "ingest", f"FILE={HANDBOOK_PDF}"]
    make_ingest_command.append(f"METADATA={metadata_file}")
    result = subprocess.run(  # noqa: S603 - fixed arguments from this test
        make_ingest_command,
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


def run_sql(statement: str, policy_name: str) -> str:
    """Run `statement` in the stack's database, with `policy_name` as the psql variable
    `policy`."""
    # The name goes in as a psql variable, quoted by psql, never formatted into the SQL.
    psql = 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -v ON_ERROR_STOP=1 -v policy="$1"'
    command = ["exec", "-T", "postgres", "sh", "-c", psql, "psql", policy_name]
    return compose(*command, stdin=f"{statement};\n").stdout.strip()


def compose(*arguments: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed arguments from this test
        ["docker", "compose", *arguments],  # noqa: S607 - docker from PATH
        cwd=REPO_ROOT,
        env=DOCKER_ENVIRONMENT,
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    )


def _wait_for_job_end_line(task_id: str) -> str | None:
    deadline = time.monotonic() + JOB_END_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        end_line = _job_end_line(task_id)
        if end_line is not None:
            return end_line
        time.sleep(POLL_INTERVAL_SECONDS)
    return None


def _job_end_line(task_id: str) -> str | None:
    worker_log = compose("logs", "--no-log-prefix", "worker").stdout
    for line in worker_log.splitlines():
        is_job_end = task_id in line and any(marker in line for marker in JOB_END_MARKERS)
        if is_job_end:
            return line
    return None
