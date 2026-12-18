"""What the clients for the two TEI (Hugging Face Text Embeddings Inference) services share: the
`embed` and `rerank` containers. Each client owns one HTTP connection pool to its service and
takes a sequence of texts.
"""

from typing import TYPE_CHECKING, Self

import httpx

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import TracebackType

    from pydantic import HttpUrl


class TeiServiceClient:
    """Owns the HTTP client for one TEI service; close it, or use it as a context manager."""

    def __init__(self, http_client: httpx.Client) -> None:
        """Take ownership of `http_client`, whose base URL is the service."""
        self._http_client = http_client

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


def http_client_for(
    service_url: HttpUrl, *, timeout_seconds: float, transport: httpx.BaseTransport | None
) -> httpx.Client:
    """An HTTP client for `service_url`; `transport` replaces the network, for tests."""
    return httpx.Client(base_url=str(service_url), timeout=timeout_seconds, transport=transport)


def reject_single_text(texts: Sequence[str], *, operation: str) -> None:
    """Raise `TypeError` when `texts` is one str instead of a sequence of them.

    A str is a sequence of str too; `operation` would silently treat each character as a text.
    """
    if isinstance(texts, str):
        message = f"{operation} takes a sequence of texts, not one str"
        raise TypeError(message)
