import logging
from contextlib import nullcontext
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, override

import pytest
from fastapi.testclient import TestClient
from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from pydantic import ConfigDict, Field
from sqlalchemy.exc import OperationalError
from structlog.testing import capture_logs

from hrcheck.api.app import INTERNAL_ERROR_MESSAGE, UNAVAILABLE_MESSAGE, create_app
from hrcheck.api.services import QuestionAnswerer
from hrcheck.embedding import EmbeddingUnavailableError
from hrcheck.grounding.grounded_answer import (
    CONTACT_HR_MESSAGE,
    NOT_COVERED_MESSAGE,
    AnswerGenerationError,
    CitedSentence,
    GroundedAnswer,
)

if TYPE_CHECKING:
    from collections.abc import Iterator, MutableMapping, Sequence

    from fastapi import FastAPI
    from langchain_core.callbacks import CallbackManagerForRetrieverRun

# Made up, and personal on purpose: it must never reach a log line or an error body.
SECRET_QUESTION = "Can I take leave for my divorce hearing?"
SECTION = Document(
    id="12",
    page_content="Employees get 25 days of annual leave.",
    metadata={
        "chunk_id": 12,
        "policy_name": "Employee handbook",
        "section_path": ["3 Leave", "3.1 Annual leave"],
        "page_start": 2,
        "page_end": 2,
    },
)
ANSWER = GroundedAnswer(
    sentences=[
        CitedSentence(
            text="You get 25 days of annual leave.",
            quote="Employees get 25 days of annual leave.",
            chunk_id=12,
            policy_name="Employee handbook",
            section_path=["3 Leave", "3.1 Annual leave"],
            page_start=2,
            page_end=2,
        )
    ],
    refusal_message=None,
    closing=CONTACT_HR_MESSAGE,
)
REFUSAL = GroundedAnswer(
    sentences=[], refusal_message=NOT_COVERED_MESSAGE, closing=CONTACT_HR_MESSAGE
)


class StubRetriever(BaseRetriever):
    """Returns `sections`, or raises `error`; remembers each question."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    sections: list[Document] = Field(default_factory=lambda: [SECTION])
    error: Exception | None = None
    questions: list[str] = Field(default_factory=list)

    @override
    def _get_relevant_documents(
        self, query: str, *, run_manager: CallbackManagerForRetrieverRun
    ) -> list[Document]:
        self.questions.append(query)
        if self.error is not None:
            raise self.error
        return self.sections


@dataclass
class StubAnswerer:
    """Returns `result`, or raises `error`; remembers each question and its sections."""

    result: GroundedAnswer = ANSWER
    error: Exception | None = None
    calls: list[tuple[str, list[Document]]] = field(default_factory=list)

    def answer(self, question: str, sections: Sequence[Document]) -> GroundedAnswer:
        self.calls.append((question, list(sections)))
        if self.error is not None:
            raise self.error
        return self.result


def app_with(retriever: StubRetriever, answerer: StubAnswerer) -> FastAPI:
    services = QuestionAnswerer(retriever=retriever, answerer=answerer)
    return create_app(lambda: nullcontext(services))


@pytest.fixture
def retriever() -> StubRetriever:
    return StubRetriever()


@pytest.fixture
def answerer() -> StubAnswerer:
    return StubAnswerer()


@pytest.fixture
def client(retriever: StubRetriever, answerer: StubAnswerer) -> Iterator[TestClient]:
    with TestClient(app_with(retriever, answerer), raise_server_exceptions=False) as test_client:
        yield test_client


@pytest.fixture
def log_events(caplog: pytest.LogCaptureFixture) -> Iterator[list[MutableMapping[str, Any]]]:
    caplog.set_level(logging.DEBUG)
    with capture_logs() as structlog_events:
        yield structlog_events


def all_log_lines(
    log_events: list[MutableMapping[str, Any]], caplog: pytest.LogCaptureFixture
) -> list[str]:
    """Every log line so far, structlog events and standard-library records alike."""
    structlog_lines = [str(event) for event in log_events]
    standard_lines = [record.getMessage() for record in caplog.records]
    return structlog_lines + standard_lines


def ask(client: TestClient, body: Any) -> Any:  # noqa: ANN401 - any JSON, valid or not
    return client.post("/ask", json=body)


def test_answer_is_returned_with_citations(client: TestClient) -> None:
    response = ask(client, {"question": "How much annual leave do I get?"})

    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["sentences"] == [
        {
            "text": "You get 25 days of annual leave.",
            "quote": "Employees get 25 days of annual leave.",
            "chunk_id": 12,
            "policy_name": "Employee handbook",
            "section_path": ["3 Leave", "3.1 Annual leave"],
            "page_start": 2,
            "page_end": 2,
        }
    ]
    assert body["refusal_message"] is None
    assert body["closing"] == CONTACT_HR_MESSAGE


def test_refusal_is_200(retriever: StubRetriever) -> None:
    with TestClient(app_with(retriever, StubAnswerer(result=REFUSAL))) as client:
        response = ask(client, {"question": "Can I bring my dog to work?"})

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {
        "sentences": [],
        "refusal_message": NOT_COVERED_MESSAGE,
        "closing": CONTACT_HR_MESSAGE,
    }


def test_question_reaches_retriever_and_answerer_stripped(
    client: TestClient, retriever: StubRetriever, answerer: StubAnswerer
) -> None:
    ask(client, {"question": "  How much leave?\n"})

    assert retriever.questions == ["How much leave?"]
    assert answerer.calls == [("How much leave?", [SECTION])]


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": ""},
        {"question": "   "},
        {"question": "x" * 1001},
        {"question": f"{SECRET_QUESTION}\x00"},
        {"question": f"{SECRET_QUESTION}\x1b"},
        {"question": 42},
        {"question": SECRET_QUESTION, "extra": 1},
        {"question": "ok", SECRET_QUESTION: 1},
    ],
)
def test_invalid_question_is_422_without_echo(client: TestClient, body: dict[str, Any]) -> None:
    response = ask(client, body)

    assert response.status_code == HTTPStatus.UNPROCESSABLE_CONTENT
    assert SECRET_QUESTION not in response.text
    assert "x" * 1001 not in response.text


def test_question_with_tab_and_newline_is_accepted(client: TestClient) -> None:
    response = ask(client, {"question": "a\tb\nc\rd"})

    assert response.status_code == HTTPStatus.OK


@pytest.mark.parametrize(
    ("error", "part"),
    [
        (AnswerGenerationError("answer model failed: ReadTimeout"), "answer_model"),
        (EmbeddingUnavailableError("embed service still failing after 1 attempts"), "embed"),
        (OperationalError("SELECT 1", {}, Exception("connection refused")), "database"),
    ],
)
def test_backend_failure_is_503(
    error: Exception,
    part: str,
    log_events: list[MutableMapping[str, Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    app = app_with(StubRetriever(error=error), StubAnswerer())
    with TestClient(app, raise_server_exceptions=False) as client:
        response = ask(client, {"question": SECRET_QUESTION})

    assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    assert response.json() == {"detail": UNAVAILABLE_MESSAGE}
    log_lines = all_log_lines(log_events, caplog)
    unavailable_lines = [line for line in log_lines if "unavailable" in line]
    assert len(unavailable_lines) == 1
    assert part in unavailable_lines[0]
    assert type(error).__name__ in unavailable_lines[0]
    assert not [line for line in log_lines if SECRET_QUESTION in line]


@pytest.mark.parametrize(
    ("error", "reason", "is_reason_logged"),
    [
        (AnswerGenerationError("answer model failed: HTTP 404"), "HTTP 404", True),
        (EmbeddingUnavailableError("embed service failing: HTTP 503"), "HTTP 503", True),
        (
            OperationalError("SELECT secret_column", {}, Exception("refused")),
            "secret_column",
            False,
        ),
    ],
)
def test_503_log_says_why_only_for_text_free_errors(
    error: Exception,
    reason: str,
    is_reason_logged: bool,  # noqa: FBT001 - a parametrized expectation
    log_events: list[MutableMapping[str, Any]],
) -> None:
    app = app_with(StubRetriever(error=error), StubAnswerer())
    with TestClient(app, raise_server_exceptions=False) as client:
        ask(client, {"question": SECRET_QUESTION})

    (unavailable,) = [event for event in log_events if event["event"] == "answer part unavailable"]
    assert (reason in str(unavailable)) is is_reason_logged


def test_unexpected_error_is_500_without_the_question(
    client: TestClient,
    answerer: StubAnswerer,
    log_events: list[MutableMapping[str, Any]],
    caplog: pytest.LogCaptureFixture,
) -> None:
    answerer.error = RuntimeError(f"boom {SECRET_QUESTION}")

    response = ask(client, {"question": SECRET_QUESTION})

    assert response.status_code == HTTPStatus.INTERNAL_SERVER_ERROR
    assert response.json() == {"detail": INTERNAL_ERROR_MESSAGE}
    log_lines = all_log_lines(log_events, caplog)
    error_lines = [line for line in log_lines if "RuntimeError" in line]
    assert len(error_lines) == 1
    assert "test_app.py" in error_lines[0]
    assert not [line for line in log_lines if SECRET_QUESTION in line]


def test_answered_question_logs_duration_not_text(
    client: TestClient, log_events: list[MutableMapping[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    ask(client, {"question": SECRET_QUESTION})

    answered = [event for event in log_events if event["event"] == "question answered"]
    assert len(answered) == 1
    assert answered[0]["refused"] is False
    assert answered[0]["duration_seconds"] >= 0
    assert not [line for line in all_log_lines(log_events, caplog) if SECRET_QUESTION in line]


def test_health(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == HTTPStatus.OK
    assert response.json() == {"status": "ok"}
