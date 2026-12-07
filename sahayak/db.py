"""Database connection: engine, sessions and the base class for tables.

DATABASE_URL picks the database: SQLite by default, PostgreSQL in Docker.
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from sahayak.config import get_settings


class Base(DeclarativeBase):
    """Every table class inherits from this."""


def utcnow() -> datetime:
    """Current time in UTC, without timezone info.

    SQLite forgets timezones, so we store plain UTC everywhere to keep comparisons simple.
    """
    return datetime.now(UTC).replace(tzinfo=None)


def _enable_sqlite_foreign_keys(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
    # SQLite ignores foreign keys unless this is switched on for each connection.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


def make_engine(database_url: str) -> Engine:
    """Create an engine. For SQLite, also create the folder and turn on foreign keys."""
    if database_url.startswith("sqlite"):
        db_path = database_url.split("///", 1)[-1]
        if db_path and db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        # FastAPI may use a session from a different thread than the one that opened it.
        engine = create_engine(database_url, connect_args={"check_same_thread": False})
        event.listen(engine, "connect", _enable_sqlite_foreign_keys)
        return engine
    return create_engine(database_url, pool_pre_ping=True)


_session_factory: sessionmaker[Session] | None = None
_database_url: str | None = None


def configure_database(database_url: str) -> sessionmaker[Session]:
    """Point the app at a database. Tests call this with a temporary SQLite file."""
    global _session_factory, _database_url
    _database_url = database_url
    _session_factory = sessionmaker(bind=make_engine(database_url), expire_on_commit=False)
    return _session_factory


def current_database_url() -> str:
    """The URL of the database in use (from settings unless a test changed it)."""
    return _database_url or get_settings().database_url


def session_factory() -> sessionmaker[Session]:
    """The session maker in use, created from settings on first use."""
    if _session_factory is None:
        return configure_database(get_settings().database_url)
    return _session_factory


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one database session per request, closed afterwards."""
    with session_factory()() as session:
        yield session
