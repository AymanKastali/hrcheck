"""The fixture handbook through `make ingest`, the real worker, embed service and Postgres.

Run with `make test-e2e` once `make up` has the stack running.
"""

from typing import TYPE_CHECKING

import pytest
from stack import run_sql

if TYPE_CHECKING:
    from stack import QueuedHandbook

pytestmark = pytest.mark.e2e

ANNUAL_LEAVE_PATH = '{"3 Leave","3.1 Annual leave"}'  # as psql prints a text array


def test_fixture_handbook_is_ingested_end_to_end(queued_handbook: QueuedHandbook) -> None:
    end_line = queued_handbook.queued.job_end_line

    assert end_line is not None, "the job did not end in time"
    assert "ingest finished" in end_line, end_line
    policy_name = queued_handbook.policy_name
    chunk_count = run_sql(
        "SELECT count(*) FROM chunks JOIN documents ON documents.id = chunks.document_id"
        " WHERE policy_name = :'policy'",
        policy_name,
    )
    section_paths = run_sql(
        "SELECT section_path FROM chunks JOIN documents ON documents.id = chunks.document_id"
        " WHERE policy_name = :'policy'",
        policy_name,
    ).splitlines()
    assert int(chunk_count) > 0
    assert ANNUAL_LEAVE_PATH in section_paths
