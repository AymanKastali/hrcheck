import json
import logging
import sys
import threading
from typing import TYPE_CHECKING

import pytest
import structlog

from hrcheck.logging_setup import configure_logging

if TYPE_CHECKING:
    from collections.abc import Iterator

    from hrcheck.settings import LogFormat

# Kept off the traceback's source lines, so only a locals dump could reveal it.
DATABASE_PASSWORD = "s3cret"
CHUNK_COUNT = 12


@pytest.fixture(autouse=True)
def restore_global_logging() -> Iterator[None]:
    root_logger = logging.getLogger()
    saved_handlers = root_logger.handlers[:]
    saved_level = root_logger.level
    saved_excepthook = sys.excepthook
    saved_thread_excepthook = threading.excepthook
    yield
    root_logger.handlers[:] = saved_handlers
    root_logger.setLevel(saved_level)
    sys.excepthook = saved_excepthook
    threading.excepthook = saved_thread_excepthook
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


def test_json_line_carries_event_level_logger_timestamp_and_context(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", "json")

    structlog.get_logger("hrcheck.test").info("document ingested", chunk_count=CHUNK_COUNT)

    line = json.loads(capsys.readouterr().err)
    assert line["event"] == "document ingested"
    assert line["level"] == "info"
    assert line["logger"] == "hrcheck.test"
    assert line["chunk_count"] == CHUNK_COUNT
    assert line["timestamp"].endswith("Z")


def test_standard_library_logs_become_json_lines_too(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")

    logging.getLogger("alembic.runtime.migration").warning("running upgrade %s", "867d6895b9e4")

    line = json.loads(capsys.readouterr().err)
    assert line["event"] == "running upgrade 867d6895b9e4"
    assert line["level"] == "warning"
    assert line["logger"] == "alembic.runtime.migration"
    assert "_record" not in line


def test_bound_context_is_added_to_every_line(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")
    structlog.contextvars.bind_contextvars(request_id="r-42")

    logging.getLogger("sqlalchemy.engine").warning("slow query")

    assert json.loads(capsys.readouterr().err)["request_id"] == "r-42"


def test_console_format_is_readable_text(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "console")

    structlog.get_logger("hrcheck.test").info("document ingested", chunk_count=12)

    output = capsys.readouterr().err
    assert "document ingested" in output
    assert "chunk_count" in output
    assert not output.startswith("{")


def test_messages_below_the_level_are_hidden(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("WARNING", "json")

    structlog.get_logger().info("routine detail")
    logging.getLogger("alembic").info("routine detail")

    assert capsys.readouterr().err == ""


def test_configuring_twice_keeps_a_single_handler() -> None:
    configure_logging("INFO", "json")
    configure_logging("INFO", "console")

    assert len(logging.getLogger().handlers) == 1


@pytest.mark.parametrize("log_format", ["json", "console"])
def test_tracebacks_never_show_local_variables(
    capsys: pytest.CaptureFixture[str], log_format: LogFormat
) -> None:
    configure_logging("INFO", log_format)

    try:
        _connect_and_fail()
    except ConnectionError:
        structlog.get_logger().exception("migration failed")

    output = capsys.readouterr().err
    assert "ConnectionError" in output
    assert DATABASE_PASSWORD not in output


def test_uncaught_exception_is_logged_as_critical(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")

    try:
        _connect_and_fail()
    except ConnectionError as error:
        sys.excepthook(type(error), error, error.__traceback__)

    line = json.loads(capsys.readouterr().err)
    assert line["level"] == "critical"
    assert line["exception"][0]["exc_type"] == "ConnectionError"


def test_keyboard_interrupt_is_left_to_python(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging("INFO", "json")

    sys.excepthook(KeyboardInterrupt, KeyboardInterrupt(), None)

    assert "critical" not in capsys.readouterr().err


def test_uncaught_exception_in_a_thread_is_logged_as_critical(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging("INFO", "json")

    worker = threading.Thread(target=_connect_and_fail, name="ingest-worker")
    worker.start()
    worker.join()

    line = json.loads(capsys.readouterr().err)
    assert line["level"] == "critical"
    assert line["thread"] == "ingest-worker"
    assert line["exception"][0]["exc_type"] == "ConnectionError"
    assert DATABASE_PASSWORD not in json.dumps(line)


def _connect_and_fail() -> None:
    connection_url = f"postgresql://hrcheck:{DATABASE_PASSWORD}@postgres/hrcheck"
    raise ConnectionError(len(connection_url))
