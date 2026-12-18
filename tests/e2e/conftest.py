"""Fixtures for the end-to-end tests: the running stack, and the fixture handbook queued once per
module.

The handbook gets a policy name unique to the run, and is deleted afterwards, but only once its
job has ended: deleting earlier would let a still-running job store it in the real database
after cleanup.
"""

import json
import subprocess
import uuid
from typing import TYPE_CHECKING

import pytest
from stack import HANDBOOK_PDF, QueuedHandbook, compose, make_ingest, run_sql

if TYPE_CHECKING:
    from collections.abc import Iterator

REQUIRED_SERVICES = {"postgres", "redis", "embed", "rerank", "ollama", "worker", "api"}


@pytest.fixture(scope="module", autouse=True)
def running_stack() -> None:
    try:
        running = compose("ps", "--status", "running", "--services").stdout.split()
    except subprocess.CalledProcessError as error:
        pytest.fail(f"docker compose failed ({error.stderr.strip()}): start Docker, then make up")
    missing = REQUIRED_SERVICES - set(running)
    if missing:
        pytest.fail(f"stack not up ({', '.join(sorted(missing))} not running): run make up first")


@pytest.fixture(scope="module")
def queued_handbook(tmp_path_factory: pytest.TempPathFactory) -> Iterator[QueuedHandbook]:
    policy_name = f"E2E handbook {uuid.uuid4().hex}"
    metadata_file = tmp_path_factory.mktemp("handbook") / "metadata.json"
    metadata_file.write_text(json.dumps({"policy_name": policy_name}))
    metadata_file.chmod(0o644)  # the container's app user (uid 1000) reads the mounted file

    queued = make_ingest(HANDBOOK_PDF, metadata_file)
    yield QueuedHandbook(policy_name, queued)

    if queued.job_end_line is None:
        still_running = f"job {queued.task_id} still running"
        pytest.fail(f"{still_running}; delete policy {policy_name!r} by hand once it ends")
    # The file first: a failing DELETE must not leave the upload behind too.
    compose("exec", "-T", "worker", "rm", "-f", f"/uploads/{queued.upload_id}")
    run_sql("DELETE FROM documents WHERE policy_name = :'policy'", policy_name)
