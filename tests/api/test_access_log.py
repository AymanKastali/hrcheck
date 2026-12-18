import logging

from hrcheck.api.access_log import AccessLogPathRedactor

# uvicorn's access line: client, method, path with query string, HTTP version, status.
ACCESS_FORMAT = '%s - "%s %s HTTP/%s" %d'


def access_record(path: str) -> logging.LogRecord:
    arguments = ("127.0.0.1:5000", "POST", path, "1.1", 200)
    return logging.LogRecord("uvicorn.access", logging.INFO, "", 0, ACCESS_FORMAT, arguments, None)


def redactor() -> AccessLogPathRedactor:
    return AccessLogPathRedactor({"/ask", "/health"})


def test_query_string_is_removed_from_a_routed_path() -> None:
    record = access_record("/ask?question=Can%20I%20take%20leave")

    is_kept = redactor().filter(record)

    assert is_kept is True
    assert record.getMessage() == '127.0.0.1:5000 - "POST /ask HTTP/1.1" 200'


def test_routed_path_without_query_string_is_unchanged() -> None:
    record = access_record("/health")

    redactor().filter(record)

    assert record.getMessage() == '127.0.0.1:5000 - "POST /health HTTP/1.1" 200'


def test_unrouted_path_is_replaced_by_a_placeholder() -> None:
    record = access_record("/ask/what-is-jane-doe's-sick-leave?x=1")

    is_kept = redactor().filter(record)

    assert is_kept is True
    assert record.getMessage() == '127.0.0.1:5000 - "POST <unrouted> HTTP/1.1" 200'


def test_record_in_another_shape_passes_untouched() -> None:
    record = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, "plain %s", ("x?y",), None)

    redactor().filter(record)

    assert record.getMessage() == "plain x?y"


def test_record_without_a_path_where_uvicorn_puts_it_passes_untouched() -> None:
    arguments = ("a", "b", 3, "d", 5)
    record = logging.LogRecord("x", logging.INFO, "", 0, "%s %s %s %s %s", arguments, None)

    redactor().filter(record)

    assert record.getMessage() == "a b 3 d 5"
