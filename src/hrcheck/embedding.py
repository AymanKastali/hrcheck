"""Turns texts into bge-m3 vectors with the `embed` TEI service: chunks at ingestion, questions
at search time.

Texts go out in batches. Transient failures (connection errors, timeouts, an overloaded or
restarting server) are retried a bounded number of times, then become an
`EmbeddingUnavailableError`; everything else becomes an `EmbeddingError` at once. Logs and error
messages never carry text: a chunk can quote a policy and a question can describe a person.
"""

import itertools
import time
from typing import TYPE_CHECKING, Annotated, Self

import httpx
import structlog
from pydantic import ConfigDict, Field, TypeAdapter, ValidationError

from hrcheck.storage.models import EMBEDDING_DIMENSIONS
from hrcheck.tei_service import TeiServiceClient, http_client_for, reject_single_text

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from hrcheck.settings import Settings

EMBED_PATH = "/embed"
# One short text embeds in well under a second on the CPU. A product budget, like reranking's,
# not an operator setting.
QUESTION_EMBED_TIMEOUT_SECONDS = 10.0
# Doubled before each later retry: 1 s, 2 s, 4 s ...
FIRST_RETRY_WAIT_SECONDS = 1.0
# TEI: 429 overloaded, 503 unhealthy; the rest are proxy or server hiccups. Other error statuses
# would fail again on retry.
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})
# Not every httpx.TransportError: a bad URL scheme or a proxy misconfiguration fails every time.
RETRYABLE_TRANSPORT_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)

type Vector = list[float]

# Hides the response in validation errors, so a misbehaving server cannot fill logs with it.
_VECTORS_RESPONSE = TypeAdapter(
    list[
        Annotated[Vector, Field(min_length=EMBEDDING_DIMENSIONS, max_length=EMBEDDING_DIMENSIONS)]
    ],
    config=ConfigDict(hide_input_in_errors=True),
)

logger = structlog.get_logger(__name__)


class EmbeddingError(RuntimeError):
    """The embed service failed or answered something unusable; the message says how."""


class EmbeddingUnavailableError(EmbeddingError):
    """The embed service kept failing in ways that pass on their own (timeouts, 429, 5xx).

    Trying again later may work.
    """


class EmbeddingClient(TeiServiceClient):
    """Embeds texts with the embed service; close it, or use it as a context manager.

    A batch that keeps timing out blocks for up to `max_attempts` timeouts plus the waits between
    them (about 6 minutes with the defaults).
    """

    def __init__(
        self,
        http_client: httpx.Client,
        *,
        batch_size: int,
        max_attempts: int,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Take ownership of `http_client`, whose base URL is the embed service."""
        if batch_size < 1:
            message = f"batch_size must be at least 1, got {batch_size}"
            raise ValueError(message)
        if max_attempts < 1:
            message = f"max_attempts must be at least 1, got {max_attempts}"
            raise ValueError(message)
        super().__init__(http_client)
        self._batch_size = batch_size
        self._max_attempts = max_attempts
        self._sleep = sleep

    @classmethod
    def for_ingestion(
        cls, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> Self:
        """Build the ingestion client for `EMBED_URL`: configured batch size, timeout and attempts.

        `transport` replaces the network, for tests.
        """
        http_client = http_client_for(
            settings.embed_url, timeout_seconds=settings.embed_timeout_seconds, transport=transport
        )
        return cls(
            http_client,
            batch_size=settings.embed_batch_size,
            max_attempts=settings.embed_max_attempts,
        )

    @classmethod
    def for_questions(
        cls, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> Self:
        """Build a client for `EMBED_URL` that embeds one question with one short attempt.

        A person is waiting, so no retries (the ingestion client's take about 6 minutes on an
        outage). `transport` replaces the network, for tests.
        """
        http_client = http_client_for(
            settings.embed_url, timeout_seconds=QUESTION_EMBED_TIMEOUT_SECONDS, transport=transport
        )
        return cls(http_client, batch_size=1, max_attempts=1)

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        """Return one vector per text, in the order given, or raise `EmbeddingError`."""
        reject_single_text(texts, operation="embed")
        batches = list(itertools.batched(texts, self._batch_size, strict=False))
        vectors = [vector for batch in batches for vector in self._embed_with_retries(batch)]
        logger.info("texts embedded", text_count=len(texts), request_count=len(batches))
        return vectors

    def _embed_with_retries(self, batch: Sequence[str]) -> list[Vector]:
        for attempt in range(1, self._max_attempts):
            try:
                return self._request_vectors(batch)
            except _TransientError as failure:
                self._wait_before_retry(attempt, failure, batch_size=len(batch))
        try:
            return self._request_vectors(batch)
        except _TransientError as failure:
            message = f"embed service still failing after {self._max_attempts} attempts: {failure}"
            raise EmbeddingUnavailableError(message) from failure

    def _request_vectors(self, batch: Sequence[str]) -> list[Vector]:
        try:
            response = self._http_client.post(EMBED_PATH, json={"inputs": list(batch)})
        except RETRYABLE_TRANSPORT_ERRORS as error:
            # The class name only: the message can carry the URL and adds nothing.
            raise _TransientError(type(error).__name__) from error
        except httpx.RequestError as error:
            message = f"cannot reach the embed service: {type(error).__name__}"
            raise EmbeddingError(message) from error

        is_retryable_status = response.status_code in RETRYABLE_STATUS_CODES
        if is_retryable_status:
            failure_summary = f"HTTP {response.status_code}"
            raise _TransientError(failure_summary)
        if response.is_error:
            # TEI's error message is left out: it can quote the input.
            message = f"embed service rejected the request: HTTP {response.status_code}"
            raise EmbeddingError(message)
        return _vectors_from(response, expected_count=len(batch))

    def _wait_before_retry(
        self, attempt: int, failure: _TransientError, *, batch_size: int
    ) -> None:
        wait_seconds = FIRST_RETRY_WAIT_SECONDS * 2 ** (attempt - 1)
        logger.warning(
            "embed request failed, retrying",
            attempt=attempt,
            max_attempts=self._max_attempts,
            failure=str(failure),
            wait_seconds=wait_seconds,
            batch_size=batch_size,
        )
        self._sleep(wait_seconds)


def _vectors_from(response: httpx.Response, *, expected_count: int) -> list[Vector]:
    try:
        vectors = _VECTORS_RESPONSE.validate_json(response.content)
    except ValidationError as error:
        message = f"embed service did not answer with {EMBEDDING_DIMENSIONS}-number vectors"
        raise EmbeddingError(message) from error

    has_one_vector_per_text = len(vectors) == expected_count
    if not has_one_vector_per_text:
        message = f"embed service answered {len(vectors)} vectors for {expected_count} texts"
        raise EmbeddingError(message)
    return vectors


class _TransientError(Exception):
    """A failure worth retrying; its message names it without any text."""
