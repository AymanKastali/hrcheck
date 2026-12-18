"""Questions through the real api, retriever and answer model, on the fixture handbook.

Run with `make test-e2e` once `make up` has the stack running. Other policies in the database,
the sample policies included, cover the same topics and may be retrieved too, so the covered
question is one only the handbook answers, and the handbook's run-unique policy name must be cited.
"""

from http import HTTPStatus
from typing import TYPE_CHECKING

import pytest
from stack import ask

from hrcheck.grounding.grounded_answer import NOT_COVERED_MESSAGE

if TYPE_CHECKING:
    from stack import QueuedHandbook

pytestmark = pytest.mark.e2e

# Only the handbook mentions a monitor, so the sample policies loaded beside it cannot answer.
HANDBOOK_ONLY_QUESTION = "Does Example Corp provide a monitor?"


@pytest.fixture(scope="module")
def ingested_handbook(queued_handbook: QueuedHandbook) -> QueuedHandbook:
    end_line = queued_handbook.queued.job_end_line
    assert end_line is not None, "the job did not end in time"
    assert "ingest finished" in end_line, end_line
    return queued_handbook


def test_covered_question_is_answered_with_a_citation(ingested_handbook: QueuedHandbook) -> None:
    response = ask(HANDBOOK_ONLY_QUESTION)

    assert response.status_code == HTTPStatus.OK, response.text
    answer = response.json()
    assert answer["refusal_message"] is None
    cited_policies = {sentence["policy_name"] for sentence in answer["sentences"]}
    assert ingested_handbook.policy_name in cited_policies, answer


@pytest.mark.xfail(reason="4.4: a 'not covered' sentence can pass the quote match", strict=False)
@pytest.mark.usefixtures("ingested_handbook")
def test_uncovered_question_is_refused() -> None:
    response = ask("Can I bring my dog to the office?")

    assert response.status_code == HTTPStatus.OK, response.text
    answer = response.json()
    assert answer["sentences"] == [], answer
    assert answer["refusal_message"] == NOT_COVERED_MESSAGE
