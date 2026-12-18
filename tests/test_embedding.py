import json
import logging
from typing import TYPE_CHECKING

import httpx
import pytest
from settings_environment import set_minimal_settings_environment
from structlog.testing import capture_logs

from hrcheck.embedding import (
    RETRYABLE_STATUS_CODES,
    EmbeddingClient,
    EmbeddingError,
    EmbeddingUnavailableError,
)
from hrcheck.settings import Settings
from hrcheck.storage.models import EMBEDDING_DIMENSIONS

if TYPE_CHECKING:
    from collections.abc import Callable

EMBED_URL = "http://embed.test"
# Made up; checked against every log line and error message.
CHUNK_TEXTS = ["Annual leave is 25 days.", "Sick leave needs a note.", "Overtime is paid."]
OVERLOADED = 429  # TEI's answer when it already serves its maximum of concurrent requests
VALIDATION_FAILED = 422  # TEI: an input could not be tokenized or validated
MODEL_FAILED = 424  # TEI: the model failed on the input

type Handler = Callable[[httpx.Request], httpx.Response]


def vector_for(text: str) -> list[float]:
    # Distinct per text, so the tests can tell which vector belongs to which text.
    text_position = float(CHUNK_TEXTS.index(text))
    return [text_position] * EMBEDDING_DIMENSIONS


def sent_texts(request: httpx.Request) -> list[str]:
    return json.loads(request.content)["inputs"]


def embed_service(request: httpx.Request) -> httpx.Response:
    vectors = [vector_for(text) for text in sent_texts(request)]
    return httpx.Response(200, json=vectors)


def failing_then_working(*failures: Handler) -> Handler:
    remaining_failures = list(failures)

    def handler(request: httpx.Request) -> httpx.Response:
        if remaining_failures:
            return remaining_failures.pop(0)(request)
        return embed_service(request)

    return handler


def answer_with(status_code: int) -> Handler:
    # TEI's error message can quote the input; this one does, to catch it leaking.
    def handler(request: httpx.Request) -> httpx.Response:
        error_body = {"error": f"cannot embed {sent_texts(request)}", "error_type": "Validation"}
        return httpx.Response(status_code, json=error_body)

    return handler


def refuse_connection(request: httpx.Request) -> httpx.Response:
    message = "connection refused"
    raise httpx.ConnectError(message, request=request)


def time_out(request: httpx.Request) -> httpx.Response:
    message = "read timed out"
    raise httpx.ReadTimeout(message, request=request)


def counting(handler: Handler, requests: list[httpx.Request]) -> Handler:
    def recording_handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return handler(request)

    return recording_handler


def a_client(
    handler: Handler,
    *,
    batch_size: int = 2,
    max_attempts: int = 3,
    waits: list[float] | None = None,
) -> EmbeddingClient:
    http_client = httpx.Client(base_url=EMBED_URL, transport=httpx.MockTransport(handler))
    recorded_waits = [] if waits is None else waits
    return EmbeddingClient(
        http_client, batch_size=batch_size, max_attempts=max_attempts, sleep=recorded_waits.append
    )


def all_messages_in_chain(error: BaseException) -> str:
    messages = []
    link: BaseException | None = error
    while link is not None:
        messages.append(str(link))
        link = link.__cause__
    return " ".join(messages)


def test_vectors_keep_input_order_across_batches() -> None:
    sent_batches: list[list[str]] = []

    def recording_service(request: httpx.Request) -> httpx.Response:
        sent_batches.append(sent_texts(request))
        return embed_service(request)

    with a_client(recording_service, batch_size=2) as client:
        vectors = client.embed(CHUNK_TEXTS)

    assert vectors == [vector_for(text) for text in CHUNK_TEXTS]
    assert sent_batches == [CHUNK_TEXTS[:2], CHUNK_TEXTS[2:]]


def test_no_texts_make_no_request() -> None:
    def unexpected_request(_request: httpx.Request) -> httpx.Response:
        pytest.fail("no request expected")

    with a_client(unexpected_request) as client:
        vectors = client.embed([])

    assert vectors == []


def test_single_string_is_rejected() -> None:
    with a_client(embed_service) as client, pytest.raises(TypeError, match="not one str"):
        client.embed(CHUNK_TEXTS[0])


@pytest.mark.parametrize(
    ("batch_size", "max_attempts", "expected_message"),
    [(0, 3, "batch_size must be at least 1, got 0"), (2, 0, "max_attempts must be at least 1")],
    ids=["zero batch size", "zero attempts"],
)
def test_client_needs_positive_batch_size_and_attempts(
    batch_size: int, max_attempts: int, expected_message: str
) -> None:
    with pytest.raises(ValueError, match=expected_message):
        a_client(embed_service, batch_size=batch_size, max_attempts=max_attempts)


@pytest.mark.parametrize(
    "failure",
    [refuse_connection, time_out, *(answer_with(code) for code in sorted(RETRYABLE_STATUS_CODES))],
    ids=["connection refused", "timeout", *(str(code) for code in sorted(RETRYABLE_STATUS_CODES))],
)
def test_transient_failures_are_retried(failure: Handler) -> None:
    with a_client(failing_then_working(failure)) as client:
        vectors = client.embed(CHUNK_TEXTS[:1])

    assert vectors == [vector_for(CHUNK_TEXTS[0])]


def test_waits_double_between_retries() -> None:
    waits: list[float] = []
    handler = failing_then_working(refuse_connection, refuse_connection)

    with a_client(handler, max_attempts=3, waits=waits) as client:
        client.embed(CHUNK_TEXTS[:1])

    expected_waits = [1.0, 2.0]  # 1 s before the second attempt, doubled before the third
    assert waits == expected_waits


@pytest.mark.parametrize("max_attempts", [1, 2])
def test_gives_up_after_max_attempts(max_attempts: int) -> None:
    attempts: list[httpx.Request] = []
    always_overloaded = counting(answer_with(OVERLOADED), attempts)

    with (
        a_client(always_overloaded, max_attempts=max_attempts) as client,
        pytest.raises(EmbeddingUnavailableError, match=f"after {max_attempts} attempts") as raised,
    ):
        client.embed(CHUNK_TEXTS[:1])

    assert len(attempts) == max_attempts
    assert CHUNK_TEXTS[0] not in all_messages_in_chain(raised.value)


@pytest.mark.parametrize("status_code", [VALIDATION_FAILED, MODEL_FAILED])
def test_client_errors_fail_without_retry(status_code: int) -> None:
    attempts: list[httpx.Request] = []

    with (
        a_client(counting(answer_with(status_code), attempts)) as client,
        pytest.raises(EmbeddingError, match=str(status_code)) as raised,
    ):
        client.embed(CHUNK_TEXTS[:1])

    assert len(attempts) == 1
    assert not isinstance(raised.value, EmbeddingUnavailableError)
    assert CHUNK_TEXTS[0] not in all_messages_in_chain(raised.value)


def test_unsupported_url_scheme_fails_without_retry() -> None:
    waits: list[float] = []
    http_client = httpx.Client(base_url="ftp://embed.test")
    client = EmbeddingClient(http_client, batch_size=1, max_attempts=3, sleep=waits.append)

    with client, pytest.raises(EmbeddingError, match="UnsupportedProtocol") as raised:
        client.embed(CHUNK_TEXTS[:1])

    assert not isinstance(raised.value, EmbeddingUnavailableError)
    assert waits == []


def too_few_vectors(request: httpx.Request) -> httpx.Response:
    all_but_the_last_text = sent_texts(request)[:-1]
    return httpx.Response(200, json=[vector_for(text) for text in all_but_the_last_text])


def too_short_vectors(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[[0.5] for _text in sent_texts(request)])


def not_json(_request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, text="<html>proxy error</html>")


@pytest.mark.parametrize(
    ("malformed_service", "expected_message"),
    [
        (too_few_vectors, "1 vectors for 2 texts"),
        (too_short_vectors, f"{EMBEDDING_DIMENSIONS}-number vectors"),
        (not_json, f"{EMBEDDING_DIMENSIONS}-number vectors"),
    ],
)
def test_malformed_responses_are_rejected(
    malformed_service: Handler, expected_message: str
) -> None:
    with (
        a_client(malformed_service) as client,
        pytest.raises(EmbeddingError, match=expected_message),
    ):
        client.embed(CHUNK_TEXTS[:2])


def test_logs_carry_no_text(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)

    with capture_logs() as structlog_events, a_client(failing_then_working(time_out)) as client:
        client.embed(CHUNK_TEXTS)

    [retry_event] = [event for event in structlog_events if event["event"].endswith("retrying")]
    assert retry_event["attempt"] == 1
    assert retry_event["failure"] == "ReadTimeout"
    for text in CHUNK_TEXTS:
        assert text not in str(structlog_events)
        assert text not in caplog.text


def test_for_ingestion_uses_configured_url_batch_size_and_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_minimal_settings_environment(monkeypatch)
    monkeypatch.setenv("EMBED_URL", EMBED_URL)
    monkeypatch.setenv("EMBED_BATCH_SIZE", "1")
    monkeypatch.setenv("EMBED_TIMEOUT_SECONDS", "7.5")
    sent_requests: list[httpx.Request] = []
    transport = httpx.MockTransport(counting(embed_service, sent_requests))

    with EmbeddingClient.for_ingestion(Settings(), transport=transport) as client:
        client.embed(CHUNK_TEXTS[:2])

    assert [str(request.url) for request in sent_requests] == [f"{EMBED_URL}/embed"] * 2
    expected_read_timeout = 7.5  # EMBED_TIMEOUT_SECONDS, applied to every phase
    assert sent_requests[0].extensions["timeout"]["read"] == expected_read_timeout
