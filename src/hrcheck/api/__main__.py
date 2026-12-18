"""`python -m hrcheck.api`: serve the API on port 8000.

Settings are read first, so a missing or bad setting stops the service before it serves.
"""

import logging
from functools import partial

import uvicorn
from starlette.routing import Route

from hrcheck.api.access_log import AccessLogPathRedactor
from hrcheck.api.app import create_app
from hrcheck.api.services import open_ask_services
from hrcheck.logging_setup import configure_logging
from hrcheck.settings import Settings

# Every interface inside the container; Compose publishes the port on 127.0.0.1 only.
LISTEN_HOST = "0.0.0.0"  # noqa: S104
LISTEN_PORT = 8000


def main() -> None:
    settings = Settings.settings_cached()
    configure_logging(settings.log_level, settings.log_format)
    app = create_app(partial(open_ask_services, settings))
    routed_paths = {route.path for route in app.routes if isinstance(route, Route)}
    logging.getLogger("uvicorn.access").addFilter(AccessLogPathRedactor(routed_paths))
    # log_config None: uvicorn's own lines, access log included, go through configure_logging.
    uvicorn.run(app, host=LISTEN_HOST, port=LISTEN_PORT, log_config=None)


if __name__ == "__main__":
    main()
