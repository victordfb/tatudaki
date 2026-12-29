import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.pool import ConnectionPoolEntry

import cava.core.alerts.infrastructure.persistence.migrations as alerts_migrations
import cava.core.collection.infrastructure.persistence.migrations as collection_migrations
import cava.core.discounts.infrastructure.persistence.migrations as discounts_migrations
import cava.core.identification.infrastructure.persistence.migrations as identification_migrations
import cava.core.monitoring.infrastructure.persistence.migrations as monitoring_migrations
import cava.core.planning.infrastructure.persistence.migrations as planning_migrations
import cava.core.purchasing.infrastructure.persistence.migrations as purchasing_migrations
import cava.core.watchlists.infrastructure.persistence.migrations as watchlists_migrations

# Each bounded context keeps its revisions in its own folder as an independent Alembic branch
# (down_revision=None on its first revision, branch_labels=("<context>",), ids "<context>_NNNN")
# and adds that folder here; upgrade_database then upgrades every branch to its head.
MIGRATION_VERSION_LOCATIONS: tuple[str, ...] = (
    str(Path(planning_migrations.__file__).parent),
    str(Path(collection_migrations.__file__).parent),
    str(Path(identification_migrations.__file__).parent),
    str(Path(monitoring_migrations.__file__).parent),
    str(Path(discounts_migrations.__file__).parent),
    str(Path(purchasing_migrations.__file__).parent),
    str(Path(alerts_migrations.__file__).parent),
    str(Path(watchlists_migrations.__file__).parent),
)

_ALEMBIC_ENVIRONMENT = Path(__file__).parent / "migrations"


def create_database_engine(database_file: Path) -> Engine:
    engine = create_engine(f"sqlite:///{database_file.as_posix()}")
    event.listen(engine, "connect", _enable_integrity_checks)
    return engine


def _alembic_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(_ALEMBIC_ENVIRONMENT))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", os.pathsep.join(MIGRATION_VERSION_LOCATIONS))
    return config


def upgrade_database(engine: Engine, target: str = "heads") -> None:
    config = _alembic_config()
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, target)


def migration_heads() -> frozenset[str]:
    """The head revision of every migration branch found on disk (one per bounded context)."""
    return frozenset(ScriptDirectory.from_config(_alembic_config()).get_heads())


def applied_heads(engine: Engine) -> frozenset[str]:
    with engine.connect() as connection:
        return frozenset(MigrationContext.configure(connection).get_current_heads())


def _enable_integrity_checks(dbapi_connection: DBAPIConnection, connection_record: ConnectionPoolEntry) -> None:
    # SQLite ships with both off, per connection.
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA recursive_triggers=ON")  # without it, INSERT OR REPLACE fires no delete trigger
    cursor.close()
