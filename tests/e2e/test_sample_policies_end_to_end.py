"""The sample policies through `make ingest-samples`, the real worker, api and answer model.

Run with `make test-e2e` once `make up` has the stack running. The samples are loaded under their
real policy names and stay loaded: re-ingesting replaces each with itself, so nothing is cleaned up.
"""

from http import HTTPStatus

import pytest
from stack import ask, ingest_samples

from hrcheck.grounding.grounded_answer import NOT_COVERED_MESSAGE

pytestmark = pytest.mark.e2e

# Each question is answered only by its policy's pinned section (see tests/policies).
QUESTIONS = [
    ("How many days of sick leave on full pay do I get in a year?", "Leave Policy"),
    (
        "How much shorter is the working day during Ramadan?",
        "Working Hours and Remote Work Policy",
    ),
    (
        "What is the mileage rate when I use my own car for business travel?",
        "Travel and Expenses Policy",
    ),
    (
        "What is the maximum value of a gift I may accept from a supplier?",
        "Code of Conduct and Disciplinary Policy",
    ),
    (
        "How is my end-of-service gratuity calculated?",
        "Probation, Performance and End of Service Policy",
    ),
]

# In no sample policy nor the handbook; the car one sits next to the travel policy's own-car rules.
UNCOVERED_QUESTIONS = [
    "Can I bring my dog to the office?",
    "Does the company pay for a gym membership?",
    "Can I use a company car for personal trips?",
]


@pytest.fixture(scope="module")
def ingested_samples() -> None:
    for queued in ingest_samples():
        assert queued.job_end_line is not None, f"job {queued.task_id} did not end in time"
        assert "ingest finished" in queued.job_end_line, queued.job_end_line


@pytest.mark.usefixtures("ingested_samples")
@pytest.mark.parametrize(("question", "policy_name"), QUESTIONS)
def test_question_is_answered_from_its_policy(question: str, policy_name: str) -> None:
    response = ask(question)

    assert response.status_code == HTTPStatus.OK, response.text
    answer = response.json()
    assert answer["refusal_message"] is None, answer
    assert policy_name in {sentence["policy_name"] for sentence in answer["sentences"]}, answer


@pytest.mark.usefixtures("ingested_samples")
@pytest.mark.parametrize("question", UNCOVERED_QUESTIONS)
def test_question_no_policy_covers_is_refused(question: str) -> None:
    response = ask(question)

    assert response.status_code == HTTPStatus.OK, response.text
    answer = response.json()
    assert answer["sentences"] == [], answer
    assert answer["refusal_message"] == NOT_COVERED_MESSAGE
