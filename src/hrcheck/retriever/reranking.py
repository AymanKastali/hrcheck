"""Orders search results by relevance to a question with the `rerank` TEI service.

One attempt, no retries: reranking runs while a person waits on the answer budget, and a failed
rerank has a cheap fallback (the fused search order), so a retry would only spend that budget.
Logs and error messages never carry text: a section can quote a policy and a question can
describe a person.
"""

from typing import TYPE_CHECKING, Self

import httpx
from pydantic import BaseModel, ConfigDict, TypeAdapter, ValidationError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import TracebackType

    from hrcheck.settings import Settings

RERANK_PATH = "/rerank"


class RerankError(RuntimeError):
    """The rerank service failed or answered something unusable; the message says how."""


class RerankClient:
    """Reranks texts with the rerank service; close it, or use it as a context manager."""

    def __init__(self, http_client: httpx.Client) -> None:
        """Take ownership of `http_client`, whose base URL is the rerank service."""
        self._http_client = http_client

    @classmethod
    def from_settings(
        cls, settings: Settings, transport: httpx.BaseTransport | None = None
    ) -> Self:
        """Build a client for `RERANK_URL` with the configured timeout.

        `transport` replaces the network, for tests.
        """
        http_client = httpx.Client(
            base_url=str(settings.rerank_url),
            timeout=settings.rerank_timeout_seconds,
            transport=transport,
        )
        return cls(http_client)

    def rerank(self, question: str, texts: Sequence[str]) -> list[int]:
        """Return the indexes of `texts`, most relevant to `question` first, or raise
        `RerankError`."""
        # A str is a sequence of str too; it would silently rerank one character per text.
        if isinstance(texts, str):
            message = "rerank takes a sequence of texts, not one str"
            raise TypeError(message)
        if not texts:
            return []
        response = self._post(question, texts)
        return _indexes_best_first(response, text_count=len(texts))

    def close(self) -> None:
        """Close the HTTP connections; the client cannot be used afterwards."""
        self._http_client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _post(self, question: str, texts: Sequence[str]) -> httpx.Response:
        # truncate: an over-long section is cut instead of rejected.
        request_body = {"query": question, "texts": list(texts), "truncate": True}
        try:
            response = self._http_client.post(RERANK_PATH, json=request_body)
        except httpx.RequestError as error:
            # The class name only: the message can carry the URL and adds nothing.
            raise RerankError(type(error).__name__) from error
        if response.is_error:
            # TEI's error message is left out: it can quote the input.
            message = f"rerank service answered HTTP {response.status_code}"
            raise RerankError(message)
        return response


def _indexes_best_first(response: httpx.Response, *, text_count: int) -> list[int]:
    try:
        ranked_texts = _RANKED_TEXTS_RESPONSE.validate_json(response.content)
    except ValidationError as error:
        message = "rerank service did not answer with a list of indexes and scores"
        raise RerankError(message) from error

    answered_indexes = sorted(ranked_text.index for ranked_text in ranked_texts)
    has_each_text_once = answered_indexes == list(range(text_count))
    if not has_each_text_once:
        message = f"rerank service did not rank each of the {text_count} texts exactly once"
        raise RerankError(message)
    # TEI already sorts by score; not relied on.
    best_first = sorted(ranked_texts, key=lambda ranked_text: ranked_text.score, reverse=True)
    return [ranked_text.index for ranked_text in best_first]


class _RankedText(BaseModel):
    """One entry of TEI's answer; other fields (the text, when asked for) are ignored."""

    index: int
    score: float


# Hides the response in validation errors, so a misbehaving server cannot fill logs with it.
_RANKED_TEXTS_RESPONSE = TypeAdapter(
    list[_RankedText], config=ConfigDict(hide_input_in_errors=True)
)
