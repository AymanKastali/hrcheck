"""`python -m hrcheck.api`: serve the API on `LISTEN_PORT`.

Settings are read first, so a missing or bad setting stops the service before it serves.
"""

import logging
from functools import partial
from typing import TYPE_CHECKING

import uvicorn
from starlette.routing import Route

from hrcheck.api.access_log import AccessLogPathRedactor
from hrcheck.api.app import create_app
from hrcheck.api.services import open_question_answerer
from hrcheck.logging_setup import configure_logging
from hrcheck.settings import Settings

if TYPE_CHECKING:
    from fastapi import FastAPI

# Every interface inside the container; Compose publishes the port on 127.0.0.1 only.
LISTEN_HOST = "0.0.0.0"  # noqa: S104
LISTEN_PORT = 8000


def main() -> None:
    settings = Settings.settings_cached()
    configure_logging(settings.log_level, settings.log_format)
    app = create_app(partial(open_question_answerer, settings))
    _redact_access_log(app)
    # log_config None: uvicorn's own lines, access log included, go through configure_logging.
    uvicorn.run(app, host=LISTEN_HOST, port=LISTEN_PORT, log_config=None)


def _redact_access_log(app: FastAPI) -> None:
    routed_paths = {route.path for route in app.routes if isinstance(route, Route)}
    logging.getLogger("uvicorn.access").addFilter(AccessLogPathRedactor(routed_paths))


if __name__ == "__main__":
    main()
