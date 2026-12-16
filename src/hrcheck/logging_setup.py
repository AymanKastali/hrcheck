"""Sends structlog events and standard-library logs (Alembic, SQLAlchemy) to one console
renderer, with Rich-formatted tracebacks.

Each entry point calls `configure_logging()` once at startup, then logs with
`structlog.get_logger(__name__)`.
"""

import logging

import structlog

# Applied to events from both libraries, so every line looks the same.
_ADD_LEVEL_LOGGER_NAME_AND_TIMESTAMP: tuple[structlog.typing.Processor, ...] = (
    structlog.stdlib.add_log_level,
    structlog.stdlib.add_logger_name,
    structlog.processors.TimeStamper(fmt="iso"),
)


def configure_logging() -> None:
    """Send structlog and standard-library logs at INFO and above to stderr, through one renderer.

    Safe to call more than once: each call replaces the previous root handler.
    """
    structlog.configure(
        processors=[
            *_ADD_LEVEL_LOGGER_NAME_AND_TIMESTAMP,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(_console_formatter())
    logging.basicConfig(handlers=[console_handler], level=logging.INFO, force=True)


def _console_formatter() -> structlog.stdlib.ProcessorFormatter:
    # Locals stay hidden: a frame can hold a secret, such as the database URL with its password.
    traceback_without_locals = structlog.dev.RichTracebackFormatter(show_locals=False)
    return structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=_ADD_LEVEL_LOGGER_NAME_AND_TIMESTAMP,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.dev.ConsoleRenderer(exception_formatter=traceback_without_locals),
        ],
    )
