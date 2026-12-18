"""Keeps client text out of uvicorn's access log: a question can sit in a query string or a path."""

import logging
from typing import TYPE_CHECKING, TypeIs

if TYPE_CHECKING:
    from collections.abc import Collection

# uvicorn's access record arguments: client, method, path with query string, version, status.
ACCESS_ARGUMENT_COUNT = 5
PATH_POSITION = 2
UNROUTED_PATH_PLACEHOLDER = "<unrouted>"


class AccessLogPathRedactor(logging.Filter):
    """Rewrites uvicorn access records to keep only routed paths, without query strings; any
    other path becomes a placeholder."""

    def __init__(self, routed_paths: Collection[str]) -> None:
        # Exact matches: the app has no path parameters. A route with one would log as unrouted.
        super().__init__()
        self._routed_paths = frozenset(routed_paths)

    def filter(self, record: logging.LogRecord) -> bool:
        arguments = record.args
        if not _is_uvicorn_access_arguments(arguments):
            return True
        path_with_query = str(arguments[PATH_POSITION])
        path, _, _query = path_with_query.partition("?")
        is_routed = path in self._routed_paths
        logged_path = path if is_routed else UNROUTED_PATH_PLACEHOLDER
        redacted_arguments = list(arguments)
        redacted_arguments[PATH_POSITION] = logged_path
        record.args = tuple(redacted_arguments)
        return True


def _is_uvicorn_access_arguments(arguments: object) -> TypeIs[tuple[object, ...]]:
    # Checks the path too, so a change to uvicorn's record shape passes through untouched.
    if not isinstance(arguments, tuple):
        return False
    has_access_shape = len(arguments) == ACCESS_ARGUMENT_COUNT
    if not has_access_shape:
        return False
    path_with_query = arguments[PATH_POSITION]
    return isinstance(path_with_query, str) and path_with_query.startswith("/")
