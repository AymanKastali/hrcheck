from functools import partial
from http import HTTPStatus
from typing import TYPE_CHECKING

import httpx
import pytest
from fastapi.testclient import TestClient
from settings_environment import set_minimal_settings_environment

from hrcheck.api.app import create_app
from hrcheck.api.services import (
    QUESTION_STATEMENT_TIMEOUT_SECONDS,
    open_question_answerer,
)
from hrcheck.embedding import QUESTION_EMBED_TIMEOUT_SECONDS, EmbeddingError
from hrcheck.retriever.policy_retriever import PolicyRetriever
from hrcheck.settings import Settings

if TYPE_CHECKING:
    from hrcheck.api.services import QuestionAnswerer


class FailingEmbedService:
    """Answers every request with HTTP 500 and remembers each one."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(HTTPStatus.INTERNAL_SERVER_ERROR)


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch) -> Settings:
    set_minimal_settings_environment(monkeypatch)
    return Settings()


def policy_retriever_of(services: QuestionAnswerer) -> PolicyRetriever:
    retriever = services.retriever
    assert isinstance(retriever, PolicyRetriever)
    return retriever


def test_question_embed_client_makes_one_short_attempt(settings: Settings) -> None:
    embed_service = FailingEmbedService()

    with open_question_answerer(settings, httpx.MockTransport(embed_service)) as services:
        embedding_client = policy_retriever_of(services).embedding_client
        with pytest.raises(EmbeddingError):
            embedding_client.embed(["How much leave?"])

    assert [request.url.path for request in embed_service.requests] == ["/embed"]
    assert embed_service.requests[0].extensions["timeout"]["read"] == QUESTION_EMBED_TIMEOUT_SECONDS


def test_services_are_closed_on_exit(settings: Settings) -> None:
    with open_question_answerer(settings, httpx.MockTransport(FailingEmbedService())) as services:
        retriever = policy_retriever_of(services)

    with pytest.raises(RuntimeError, match="closed"):
        retriever.embedding_client.embed(["How much leave?"])
    with pytest.raises(RuntimeError, match="closed"):
        retriever.rerank_client.rerank("How much leave?", ["A section."])


def test_app_starts_and_stops_on_real_builders(settings: Settings) -> None:
    transport = httpx.MockTransport(FailingEmbedService())
    app = create_app(partial(open_question_answerer, settings, transport))

    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == HTTPStatus.OK


def test_question_queries_are_time_limited(settings: Settings) -> None:
    with open_question_answerer(settings, httpx.MockTransport(FailingEmbedService())) as services:
        engine = policy_retriever_of(services).session_factory.kw["bind"]

    statement_timeout_milliseconds = QUESTION_STATEMENT_TIMEOUT_SECONDS * 1000
    assert engine.url.query["options"] == f"-c statement_timeout={statement_timeout_milliseconds}"
