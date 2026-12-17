import logging
import os
import subprocess
import sys
import threading
from typing import TYPE_CHECKING

import pytest
import structlog
from celery.app.log import Logging
from settings_environment import REQUIRED_VARIABLES

from hrcheck.worker.celery_app import BROKER_VISIBILITY_TIMEOUT_SECONDS, app
from hrcheck.worker.tasks import HARD_TIME_LIMIT_SECONDS, INGEST_DOCUMENT_TASK_NAME

if TYPE_CHECKING:
    from collections.abc import Iterator

SUBPROCESS_TIMEOUT_SECONDS = 60
# Nothing but PATH: no Settings variable, so any read of them fails.
EMPTY_ENVIRONMENT = {"PATH": os.environ["PATH"]}
DEFAULT_REDIS_URL = "redis://redis:6379/0"
TWO_HOURS_IN_SECONDS = 7200


@pytest.fixture
def restore_global_logging(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    root_logger = logging.getLogger()
    saved_handlers = root_logger.handlers[:]
    saved_level = root_logger.level
    saved_excepthook = sys.excepthook
    saved_thread_excepthook = threading.excepthook
    # Celery sets up logging once per process; the flag would make this test a no-op on rerun.
    monkeypatch.setattr(Logging, "_setup", False)
    yield
    root_logger.handlers[:] = saved_handlers
    root_logger.setLevel(saved_level)
    sys.excepthook = saved_excepthook
    threading.excepthook = saved_thread_excepthook
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


def run_python(
    *arguments: str, environment: dict[str, str] = EMPTY_ENVIRONMENT
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - our own interpreter and fixed arguments
        [sys.executable, *arguments],
        env=environment,
        capture_output=True,
        text=True,
        timeout=SUBPROCESS_TIMEOUT_SECONDS,
        check=False,
    )


def test_importing_the_app_needs_no_environment() -> None:
    result = run_python("-c", "import hrcheck.worker.celery_app, hrcheck.worker.tasks")

    assert result.returncode == 0, result.stderr


def test_worker_refuses_to_start_with_invalid_settings() -> None:
    result = run_python("-m", "celery", "-A", "hrcheck.worker.celery_app", "worker")

    assert result.returncode != 0
    assert "answer_model" in result.stdout + result.stderr  # pydantic names the missing field


def test_broker_is_the_configured_redis() -> None:
    result = run_python(
        "-c",
        "from hrcheck.worker.celery_app import app; print(app.conf.broker_url)",
        environment=EMPTY_ENVIRONMENT | REQUIRED_VARIABLES,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == DEFAULT_REDIS_URL


def test_reading_the_broker_fails_with_invalid_settings() -> None:
    # Celery's signals log and swallow errors; the broker must never fall back to its default.
    result = run_python("-c", "from hrcheck.worker.celery_app import app; app.conf.broker_url")

    assert result.returncode != 0
    assert "answer_model" in result.stderr


def test_one_job_per_process() -> None:
    assert app.conf.worker_prefetch_multiplier == 1
    assert app.conf.broker_transport_options == {"visibility_timeout": TWO_HOURS_IN_SECONDS}
    assert not app.conf.task_reject_on_worker_lost  # a job that kills its process is not requeued
    assert BROKER_VISIBILITY_TIMEOUT_SECONDS > HARD_TIME_LIMIT_SECONDS


def test_worker_loads_the_ingest_task() -> None:
    app.loader.import_default_modules()

    assert INGEST_DOCUMENT_TASK_NAME in app.tasks


@pytest.mark.usefixtures("restore_global_logging")
def test_celery_hands_logging_setup_to_hrcheck() -> None:
    app.log.setup_logging_subsystem()

    [handler] = logging.getLogger().handlers
    assert isinstance(handler.formatter, structlog.stdlib.ProcessorFormatter)
