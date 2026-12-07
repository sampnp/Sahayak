"""Apply database migrations from code (the same as running `alembic upgrade head`).

The API calls this at startup, so the tables always exist and match the models.
"""

from alembic import command
from alembic.config import Config

from sahayak.config import PROJECT_ROOT


def upgrade_database(database_url: str | None = None) -> None:
    config = Config(str(PROJECT_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(PROJECT_ROOT / "migrations"))
    config.attributes["configure_logger"] = False  # keep the app's own logging setup
    if database_url:
        config.attributes["database_url"] = database_url
    command.upgrade(config, "head")
