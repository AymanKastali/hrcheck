import logging
from typing import TYPE_CHECKING

import pytest
import structlog

from hrcheck.logging_setup import configure_logging

if TYPE_CHECKING:
    from collections.abc import Iterator

# Kept off the traceback's source lines, so only a locals dump could reveal it.
DATABASE_PASSWORD = "s3cret"


@pytest.fixture(autouse=True)
def restore_global_logging() -> Iterator[None]:
    root_logger = logging.getLogger()
    saved_handlers = root_logger.handlers[:]
    saved_level = root_logger.level
    yield
    root_logger.handlers[:] = saved_handlers
    root_logger.setLevel(saved_level)
    structlog.reset_defaults()


def test_structlog_events_render_with_level_and_context(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    structlog.get_logger("hrcheck.test").info("document ingested", chunk_count=12)

    output = capsys.readouterr().err
    assert "info" in output
    assert "document ingested" in output
    assert "chunk_count" in output
    assert "12" in output


def test_standard_library_logs_go_through_the_same_renderer(
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging()

    logging.getLogger("alembic.runtime.migration").warning("running upgrade")

    output = capsys.readouterr().err
    assert "warning" in output
    assert "running upgrade" in output
    assert "_record" not in output


def test_configuring_twice_keeps_a_single_handler() -> None:
    configure_logging()
    configure_logging()

    assert len(logging.getLogger().handlers) == 1


def test_tracebacks_never_show_local_variables(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    try:
        _connect_and_fail()
    except ConnectionError:
        structlog.get_logger().exception("migration failed")

    output = capsys.readouterr().err
    assert "ConnectionError" in output
    assert DATABASE_PASSWORD not in output


def _connect_and_fail() -> None:
    connection_url = f"postgresql://hrcheck:{DATABASE_PASSWORD}@postgres/hrcheck"
    raise ConnectionError(len(connection_url))


def test_debug_messages_are_hidden(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    structlog.get_logger().debug("noisy detail")

    assert "noisy detail" not in capsys.readouterr().err
