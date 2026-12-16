"""Where the database lives, as a SQLAlchemy URL."""

from typing import TYPE_CHECKING

from sqlalchemy import URL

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
