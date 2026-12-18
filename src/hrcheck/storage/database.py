"""Where the database lives, and the engine every service connects through."""

from typing import TYPE_CHECKING

from sqlalchemy import URL, Engine, create_engine

if TYPE_CHECKING:
    from hrcheck.settings import Settings


def database_url(settings: Settings) -> URL:
    # URL.create escapes the password, so characters like `@` or `/` cannot break the address.
    return URL.create(
        "postgresql+psycopg",
        username=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        host=settings.postgres_host,
        database=settings.postgres_db,
    )


def create_database_engine(settings: Settings) -> Engine:
    # Hidden parameters: a failed insert would otherwise log chunk text and vectors.
    # Pre-ping: requests and jobs can be rare, so a pooled connection may have died while idle.
    return create_engine(database_url(settings), hide_parameters=True, pool_pre_ping=True)
