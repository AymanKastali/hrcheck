"""Helpers for the end-to-end tests: Compose, psql and `make ingest` against the running stack."""

import json
import os
import subprocess
import time
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import httpx
import pytest

REPO_ROOT = Path(__file__).parents[2]
HANDBOOK_PDF = REPO_ROOT / "tests" / "fixtures" / "handbook.pdf"
SAMPLE_POLICIES_DIR = REPO_ROOT / "policies"
ASK_URL = "http://127.0.0.1:8000/ask"
ASK_TIMEOUT_SECONDS = 90  # above ANSWER_TIMEOUT_SECONDS (60) plus retrieval
DOCKER_ENVIRONMENT = os.environ | {"DOCKER_CONTEXT": "default"}  # stack rule: native Docker Engine
# The task's 30-minute hard limit plus its retry waits (60 + 120 + 240 s, rounded up).
JOB_END_TIMEOUT_SECONDS = 45 * 60
POLL_INTERVAL_SECONDS = 10
# What the worker (or Celery, for an unexpected error) logs when a job ends.
JOB_END_MARKERS = ("ingest finished", "ingest rejected", "ingest timed out", "raised unexpected")


@dataclass
class QueuedIngest:
    upload_id: str
    task_id: str

    @cached_property
    def job_end_line(self) -> str | None:
        """The worker's last line for this job; waits for it on first use, None on timeout."""
        return _wait_for_job_end_line(self.task_id)


@dataclass(frozen=True)
class QueuedHandbook:
    policy_name: str  # unique to the run, so the tests can tell the handbook from other policies
    queued: QueuedIngest


def make_ingest(document: Path, metadata_file: Path) -> QueuedIngest:
    """Queue `document` under the policy name in `metadata_file` with `make ingest`."""
    queued = _run_make("ingest", f"FILE={document}", f"METADATA={metadata_file}")
    if len(queued) != 1:
        # Queued, but untraceable: say what to clean up rather than fail silently.
        policy_name = json.loads(metadata_file.read_text())["policy_name"]
        pytest.fail(f"make ingest printed {len(queued)} ID lines; check {policy_name!r} by hand")
    return queued[0]


def ingest_samples() -> list[QueuedIngest]:
    """Queue every sample policy in policies/ with `make ingest-samples`."""
    queued = _run_make("ingest-samples")
    expected = len(list(SAMPLE_POLICIES_DIR.glob("*.pdf")))
    if len(queued) != expected:
        pytest.fail(f"{len(queued)} of {expected} samples queued; check policies/ by hand")
    return queued


def ask(question: str) -> httpx.Response:
    return httpx.post(ASK_URL, json={"question": question}, timeout=ASK_TIMEOUT_SECONDS)


def run_sql(statement: str, policy_name: str) -> str:
    """Run `statement` in the stack's database, with `policy_name` as the psql variable
    `policy`."""
    # The name goes in as a psql variable, quoted by psql, never formatted into the SQL.
    psql = 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tA -v ON_ERROR_STOP=1 -v policy="$1"'
    command = ["exec", "-T", "postgres", "sh", "-c", psql, "psql", policy_name]
    return compose(*command, stdin=f"{statement};\n").stdout.strip()


def _run_make(*arguments: str) -> list[QueuedIngest]:
    """Run make, assert it succeeded, and return one job per `upload_id=… task_id=…` line."""
    result = subprocess.run(  # noqa: S603 - fixed arguments from this test
        ["make", "--no-print-directory", *arguments],  # noqa: S607 - make from PATH
        cwd=REPO_ROOT,
        env=DOCKER_ENVIRONMENT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    ids_lines = [line for line in result.stdout.splitlines() if line.startswith("upload_id=")]
    ids = [dict(field.split("=", 1) for field in line.split()) for line in ids_lines]
    return [QueuedIngest(line_ids["upload_id"], line_ids["task_id"]) for line_ids in ids]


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
