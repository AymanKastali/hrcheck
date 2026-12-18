"""Where the database lives, and the engine every service connects through."""

from typing import TYPE_CHECKING

from sqlalchemy import URL, Engine, create_engine

if TYPE_CHECKING:
    from hrcheck.settings import Settings

# An unreachable database fails a connection attempt after this long instead of hanging.
CONNECT_TIMEOUT_SECONDS = 5
MILLISECONDS_PER_SECOND = 1000


def database_url(settings: Settings) -> URL:
    """The configured database's SQLAlchemy URL, password escaped."""
    # URL.create escapes the password, so characters like `@` or `/` cannot break the address.
    return URL.create(
        "postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        database=settings.postgres_db,
    )


def create_database_engine(
    settings: Settings, *, statement_timeout_seconds: int | None = None
) -> Engine:
    """An engine for the configured database that never logs statement parameters.

    With `statement_timeout_seconds`, Postgres cancels any statement that runs longer.
    """
    connection_options = {"connect_timeout": str(CONNECT_TIMEOUT_SECONDS)}
    if statement_timeout_seconds is not None:
        statement_timeout_milliseconds = statement_timeout_seconds * MILLISECONDS_PER_SECOND
        connection_options["options"] = f"-c statement_timeout={statement_timeout_milliseconds}"
    url = database_url(settings).update_query_dict(connection_options)
    # Hidden parameters: a failed statement would otherwise log its parameters (chunk text,
    # vectors, or the question being searched for).
    # Pre-ping: requests and jobs can be rare, so a pooled connection may have died while idle.
    return create_engine(url, hide_parameters=True, pool_pre_ping=True)
