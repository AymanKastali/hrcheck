import json
import logging
from typing import TYPE_CHECKING

import httpx
import pytest
from settings_environment import set_minimal_settings_environment
from structlog.testing import capture_logs

from hrcheck.retriever.reranking import RerankClient, RerankError
from hrcheck.settings import Settings

if TYPE_CHECKING:
    from collections.abc import Callable

RERANK_URL = "http://rerank"
# Made up; checked against every log line and error message.
QUESTION = "secret question"
TEXTS = ["secret text 0", "secret text 1", "secret text 2"]

type Handler = Callable[[httpx.Request], httpx.Response]


def client_for(handler: Handler) -> RerankClient:
    http_client = httpx.Client(base_url=RERANK_URL, transport=httpx.MockTransport(handler))
    return RerankClient(http_client)


def answer_json(body: object) -> Handler:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    return handler


def counting(handler: Handler, requests: list[httpx.Request]) -> Handler:
    def recording_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    return recording_handler


def answer_with(status_code: int) -> Handler:
    # TEI's error message can quote the input; this one does, to catch it leaking.
    def handler(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        error_body = {"error": f"cannot rerank {sent['query']} {sent['texts']}"}
        return httpx.Response(status_code, json=error_body)

    return handler


def refuse_connection(request: httpx.Request) -> httpx.Response:
    message = "connection refused"
    raise httpx.ConnectError(message, request=request)


def time_out(request: httpx.Request) -> httpx.Response:
    message = "read timed out"
    raise httpx.ReadTimeout(message, request=request)


def test_returns_indexes_best_first() -> None:
    scores = [{"index": 1, "score": 0.2}, {"index": 0, "score": 0.9}, {"index": 2, "score": 0.5}]

    with client_for(answer_json(scores)) as client:
        assert client.rerank(QUESTION, TEXTS) == [0, 2, 1]


def test_sends_question_texts_and_truncate() -> None:
    requests: list[httpx.Request] = []
    scores = [{"index": index, "score": 0.5} for index in range(len(TEXTS))]

    with client_for(counting(answer_json(scores), requests)) as client:
        client.rerank(QUESTION, TEXTS)

    (request,) = requests
    assert request.url.path == "/rerank"
    assert json.loads(request.content) == {"query": QUESTION, "texts": TEXTS, "truncate": True}


def test_ignores_extra_response_fields() -> None:
    scores = [
        {"index": 1, "score": 0.9, "text": TEXTS[1]},
        {"index": 0, "score": 0.1, "text": TEXTS[0]},
    ]

    with client_for(answer_json(scores)) as client:
        assert client.rerank(QUESTION, TEXTS[:2]) == [1, 0]


def test_no_texts_make_no_request() -> None:
    requests: list[httpx.Request] = []

    with client_for(counting(answer_json([]), requests)) as client:
        assert client.rerank(QUESTION, []) == []

    assert requests == []


def test_single_string_is_rejected() -> None:
    with client_for(answer_json([])) as client, pytest.raises(TypeError):
        client.rerank(QUESTION, TEXTS[0])


@pytest.mark.parametrize(
    "failure", [time_out, refuse_connection, answer_with(400), answer_with(429), answer_with(503)]
)
def test_failures_raise_rerank_error(failure: Handler) -> None:
    requests: list[httpx.Request] = []

    with client_for(counting(failure, requests)) as client, pytest.raises(RerankError):
        client.rerank(QUESTION, TEXTS)

    assert len(requests) == 1


def not_json(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, content=b"not json")


@pytest.mark.parametrize(
    "malformed",
    [
        not_json,
        answer_json({}),
        answer_json([{"index": 0, "score": 0.9}, {"index": 1, "score": 0.5}]),
        answer_json(
            [{"index": 0, "score": 0.9}, {"index": 0, "score": 0.5}, {"index": 1, "score": 0.1}]
        ),
        answer_json(
            [{"index": 0, "score": 0.9}, {"index": 1, "score": 0.5}, {"index": 3, "score": 0.1}]
        ),
        answer_json(
            [{"index": 0, "score": "high"}, {"index": 1, "score": 0.5}, {"index": 2, "score": 0.1}]
        ),
    ],
    ids=["not-json", "object", "missing-index", "repeated-index", "out-of-range", "bad-score"],
)
def test_malformed_responses_raise_rerank_error(malformed: Handler) -> None:
    with client_for(malformed) as client, pytest.raises(RerankError):
        client.rerank(QUESTION, TEXTS)


def test_errors_and_logs_carry_no_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    with (
        capture_logs() as events,
        client_for(answer_with(503)) as client,
        pytest.raises(RerankError) as error,
    ):
        client.rerank(QUESTION, TEXTS)

    for secret in [QUESTION, *TEXTS]:
        assert secret not in str(error.value)
        assert secret not in caplog.text
        assert secret not in str(events)


def test_from_settings_uses_configured_url_and_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    set_minimal_settings_environment(monkeypatch)
    monkeypatch.setenv("RERANK_URL", "http://rerank.test:8080")
    monkeypatch.setenv("RERANK_TIMEOUT_SECONDS", "7.5")
    requests: list[httpx.Request] = []
    scores = [{"index": 0, "score": 0.5}]
    transport = httpx.MockTransport(counting(answer_json(scores), requests))

    with RerankClient.from_settings(Settings(), transport=transport) as client:
        client.rerank(QUESTION, TEXTS[:1])

    (request,) = requests
    assert str(request.url) == "http://rerank.test:8080/rerank"
    assert request.extensions["timeout"] == {
        "connect": 7.5,
        "read": 7.5,
        "write": 7.5,
        "pool": 7.5,
    }


@pytest.mark.parametrize("failure", [time_out, refuse_connection])
def test_unreachable_service_error_names_the_service(failure: Handler) -> None:
    with client_for(failure) as client, pytest.raises(RerankError, match="rerank service"):
        client.rerank(QUESTION, TEXTS)
