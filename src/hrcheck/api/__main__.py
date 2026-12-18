"""`python -m hrcheck.api`: serve the API on port 8000.

Settings are read first, so a missing or bad setting stops the service before it serves.
"""

from functools import partial

import uvicorn

from hrcheck.api.app import create_app
from hrcheck.api.services import open_ask_services
from hrcheck.logging_setup import configure_logging
from hrcheck.settings import Settings

# Compose publishes the port on 127.0.0.1 only.
LISTEN_HOST = "0.0.0.0"  # noqa: S104 - every interface inside the container
LISTEN_PORT = 8000


def main() -> None:
    settings = Settings.settings_cached()
    configure_logging(settings.log_level, settings.log_format)
    app = create_app(partial(open_ask_services, settings))
    # log_config None: uvicorn's own lines, access log included, go through configure_logging.
    uvicorn.run(app, host=LISTEN_HOST, port=LISTEN_PORT, log_config=None)


if __name__ == "__main__":
    main()
