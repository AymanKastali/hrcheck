"""Sends structlog events and standard-library logs (Alembic, SQLAlchemy) to stderr in one format:
JSON lines for log collectors, or colored text with Rich tracebacks for reading by hand.

Each entry point calls `configure_logging()` once at startup, then logs with
`structlog.get_logger(__name__)`. Context bound with `structlog.contextvars.bind_contextvars()`,
such as a request ID, is added to every line logged in that context.
"""

import logging
import sys
import threading
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from types import TracebackType

    from hrcheck.settings import LogFormat, LogLevel

# Applied to events from both libraries, so every line carries the same fields.
_FIELDS_ON_EVERY_LINE: tuple[structlog.typing.Processor, ...] = (
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.processors.TimeStamper(fmt="iso", utc=True),
)

# Both renderers show frame locals by default; a frame can hold a secret, such as the database URL.
_SHOW_FRAME_LOCALS = False


def configure_logging(level: LogLevel, log_format: LogFormat) -> None:
    """Send logs at `level` and above to stderr as `log_format`.

    Also installs exception hooks that log uncaught exceptions, on any thread, at CRITICAL.
    Safe to call more than once: each call replaces the previous root handler and hooks.
    """
    structlog.configure(
        processors=[*_FIELDS_ON_EVERY_LINE, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    stderr_handler = logging.StreamHandler()
    stderr_handler.setFormatter(_formatter_for(log_format))
    logging.basicConfig(handlers=[stderr_handler], level=level, force=True)
    sys.excepthook = _log_uncaught_exception
    threading.excepthook = _log_uncaught_thread_exception


def _formatter_for(log_format: LogFormat) -> structlog.stdlib.ProcessorFormatter:
    rendering_steps = _json_steps() if log_format == "json" else _console_steps()
    return structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=_FIELDS_ON_EVERY_LINE,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *rendering_steps],
    )


def _json_steps() -> list[structlog.typing.Processor]:
    traceback_as_dict = structlog.tracebacks.ExceptionDictTransformer(
        show_locals=_SHOW_FRAME_LOCALS
    )
    return [
        structlog.processors.ExceptionRenderer(traceback_as_dict),
        structlog.processors.JSONRenderer(),
    ]


def _console_steps() -> list[structlog.typing.Processor]:
    traceback_with_rich = structlog.dev.RichTracebackFormatter(show_locals=_SHOW_FRAME_LOCALS)
    return [structlog.dev.ConsoleRenderer(exception_formatter=traceback_with_rich)]


def _log_uncaught_exception(
    exception_type: type[BaseException],
    exception: BaseException,
    traceback: TracebackType | None,
) -> None:
    # Ctrl+C keeps Python's short message instead of a critical log line.
    is_interrupted_by_user = issubclass(exception_type, KeyboardInterrupt)
    if is_interrupted_by_user:
        sys.__excepthook__(exception_type, exception, traceback)
        return
    exception_info = (exception_type, exception, traceback)
    structlog.get_logger(__name__).critical("uncaught exception", exc_info=exception_info)


def _log_uncaught_thread_exception(hook_arguments: threading.ExceptHookArgs) -> None:
    # A thread stopped by SystemExit ends quietly, as Python's own hook does.
    is_thread_exit = hook_arguments.exc_type is SystemExit
    if is_thread_exit:
        return
    exception_info = (
        hook_arguments.exc_type,
        hook_arguments.exc_value,
        hook_arguments.exc_traceback,
    )
    thread_name = getattr(hook_arguments.thread, "name", None)
    structlog.get_logger(__name__).critical(
        "uncaught exception in thread", thread=thread_name, exc_info=exception_info
    )
