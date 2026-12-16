"""Runs migrations on the connection the caller passes in, or else on the configured database."""

import structlog
from alembic import context
from sqlalchemy import Connection, create_engine, pool

from hrcheck.logging_setup import configure_logging
from hrcheck.settings import Settings
from hrcheck.storage.database import database_url
from hrcheck.storage.models import Base


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_on_configured_database() -> None:
    # A settings error prints before logging exists; its message never echoes the input.
    settings = Settings.settings_cached()
    configure_logging(settings.log_level, settings.log_format)
    try:
        engine = create_engine(database_url(settings), poolclass=pool.NullPool)
        with engine.connect() as connection:
            run_migrations(connection)
    except Exception:
        # The Alembic CLI catches errors and prints them as plain text, so log one first.
        structlog.get_logger(__name__).exception("migration failed")
        raise


if context.is_offline_mode():
    message = "offline (--sql) mode is not supported; run migrations against a database"
    raise SystemExit(message)

# Tests pass their own connection, Alembic's recipe for sharing one.
shared_connection = context.config.attributes.get("connection")
if shared_connection is None:
    run_migrations_on_configured_database()
else:
    run_migrations(shared_connection)
