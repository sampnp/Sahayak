"""Alembic environment: tells Alembic which database to use and what the tables look like.

The database URL comes from our settings (DATABASE_URL), not from alembic.ini,
so there is only one place to configure it.
"""

from logging.config import fileConfig

from alembic import context

from sahayak import models  # noqa: F401  (importing registers every table on Base.metadata)
from sahayak.config import get_settings
from sahayak.db import Base, make_engine

config = context.config

# Set up logging from alembic.ini, unless the app already did (when called from code).
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def database_url() -> str:
    # Code (tests, app startup) can pass a URL; otherwise use the app settings.
    return config.attributes.get("database_url") or get_settings().database_url


def run_migrations_offline() -> None:
    """Write the SQL to the screen instead of running it (alembic upgrade --sql)."""
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect to the database and apply the migrations."""
    url = database_url()
    engine = make_engine(url)
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # SQLite can't ALTER most things; "batch" mode copies the table instead.
            render_as_batch=url.startswith("sqlite"),
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
