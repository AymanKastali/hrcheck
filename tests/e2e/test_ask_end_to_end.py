"""Questions through the real api, retriever and answer model, on the fixture handbook.

Run with `make test-e2e` once `make up` has the stack running. Other policies already in the
database may be retrieved too; the asserts only need the handbook's section to be cited.
"""

from http import HTTPStatus
from typing import TYPE_CHECKING

import httpx
import pytest

from hrcheck.grounding.grounded_answer import NOT_COVERED_MESSAGE

if TYPE_CHECKING:
    from stack import QueuedHandbook

pytestmark = pytest.mark.e2e

ASK_URL = "http://127.0.0.1:8000/ask"
ASK_TIMEOUT_SECONDS = 90  # above ANSWER_TIMEOUT_SECONDS (60) plus retrieval
ANNUAL_LEAVE_SECTION = "3.1 Annual leave"


@pytest.fixture(scope="module")
def ingested_handbook(queued_handbook: QueuedHandbook) -> QueuedHandbook:
    end_line = queued_handbook.job_end_line
    assert end_line is not None, "the job did not end in time"
    assert "ingest finished" in end_line, end_line
    return queued_handbook


def ask(question: str) -> httpx.Response:
    return httpx.post(ASK_URL, json={"question": question}, timeout=ASK_TIMEOUT_SECONDS)


@pytest.mark.usefixtures("ingested_handbook")
def test_covered_question_is_answered_with_a_citation() -> None:
    response = ask("How many days of annual leave do I get?")

    assert response.status_code == HTTPStatus.OK, response.text
    answer = response.json()
    assert answer["refusal_message"] is None
    cited_sections = [sentence["section_path"][-1] for sentence in answer["sentences"]]
    assert ANNUAL_LEAVE_SECTION in cited_sections, answer


@pytest.mark.usefixtures("ingested_handbook")
def test_uncovered_question_is_refused() -> None:
    response = ask("Can I bring my dog to the office?")

    assert response.status_code == HTTPStatus.OK, response.text
    answer = response.json()
    assert answer["sentences"] == [], answer
    assert answer["refusal_message"] == NOT_COVERED_MESSAGE
