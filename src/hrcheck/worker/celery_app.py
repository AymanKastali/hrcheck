"""The Celery app the worker runs: `celery -A hrcheck.worker.celery_app worker`.

Importing this module reads no environment, so producers and tests can import it freely.
`Settings` is read when Celery first needs its configuration: at worker start, so a missing or
malformed variable stops the worker there. Celery hands logging to `configure_logging`, so
worker lines share the format of the other services.
"""

from celery import Celery, signals

from hrcheck.logging_setup import configure_logging
from hrcheck.settings import Settings

# Above the task's hard time limit, so Redis never hands a running job to a second worker.
BROKER_VISIBILITY_TIMEOUT_SECONDS = 2 * 60 * 60


class _ConfiguredFromSettings(Celery):
    def on_configure(self) -> None:
        # A method, not the `on_configure` signal: Celery's signals log and swallow errors, and a
        # broker that silently fell back to Celery's default would hide a bad configuration.
        self.conf.broker_url = str(Settings.settings_cached().redis_url)


app = _ConfiguredFromSettings("hrcheck", include=["hrcheck.worker.tasks"])
# Applied on first use, like the broker address above.
app.conf.update(
    # One job per worker process: an ingest runs for minutes, and a prefetched job would wait.
    worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": BROKER_VISIBILITY_TIMEOUT_SECONDS},
)


# Connecting this signal stops Celery from configuring logging itself; prefork children inherit
# the configuration.
@signals.setup_logging.connect
def _use_hrcheck_logging(**_: object) -> None:
    settings = Settings.settings_cached()
    configure_logging(settings.log_level, settings.log_format)
