import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid7

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.monitoring.domain.monitoring_run import MonitoringRun
from cava.core.monitoring.domain.schedule import Trigger
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.persistence.migrations import (
    monitoring_0001_create_watched_products as first,
)
from cava.core.monitoring.infrastructure.persistence.migrations import (
    monitoring_0002_create_monitoring_runs as second,
)
from cava.core.monitoring.infrastructure.persistence.sqlite_monitoring_run_repository import (
    SqliteMonitoringRunRepository,
)
from cava.core.monitoring.infrastructure.persistence.sqlite_watched_product_repository import (
    SqliteWatchedProductRepository,
)
from tests.monitoring_world import completed_source, sao_paulo

RUN_TABLES = {"monitoring_runs", "monitoring_run_sources", "monitoring_run_lists"}
RUN_TRIGGERS = {
    "monitoring_runs_reject_delete",
    "monitoring_runs_reject_update_when_finished",
    "monitoring_run_sources_reject_delete",
    "monitoring_run_sources_reject_insert_when_finished",
    "monitoring_run_sources_reject_update_when_finished",
    "monitoring_run_lists_reject_delete",
    "monitoring_run_lists_reject_insert_when_finished",
    "monitoring_run_lists_reject_update_when_finished",
}


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return create_database_engine(tmp_path / "cava.db")


def migrate(engine: Engine, revision: str, *, down: bool = False) -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(database.__file__).parent / "migrations"))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", os.pathsep.join(MIGRATION_VERSION_LOCATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        (command.downgrade if down else command.upgrade)(config, revision)


def names_in_schema(engine: Engine, kind: str) -> set[str]:
    with engine.connect() as connection:
        return set(
            connection.execute(text("SELECT name FROM sqlite_master WHERE type = :kind"), {"kind": kind}).scalars()
        )


def revisions_of(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())


def test_the_revision_follows_the_first_one_on_the_same_branch() -> None:
    assert second.revision == "monitoring_0002"
    assert second.down_revision == "monitoring_0001"
    assert second.branch_labels is None
    assert first.branch_labels == ("monitoring",)
    assert first.down_revision is None


def test_upgrading_creates_the_three_tables_the_index_and_every_trigger(engine: Engine) -> None:
    upgrade_database(engine)

    assert set(inspect(engine).get_table_names()) >= RUN_TABLES
    assert names_in_schema(engine, "trigger") >= RUN_TRIGGERS
    assert "ix_monitoring_runs_due_at" in {index["name"] for index in inspect(engine).get_indexes("monitoring_runs")}
    assert "monitoring_0002" in revisions_of(engine)
    assert "monitoring_0001" not in revisions_of(engine)


def test_upgrading_from_the_first_revision_keeps_the_watched_products(engine: Engine) -> None:
    migrate(engine, "monitoring_0001")
    watched = SqliteWatchedProductRepository(engine)
    entry = WatchedProduct(uuid7(), datetime(2026, 12, 27, 11, 0, tzinfo=UTC))
    watched.watch(entry)
    assert not RUN_TABLES & set(inspect(engine).get_table_names())

    upgrade_database(engine)

    assert watched.list_all() == (entry,)
    assert set(inspect(engine).get_table_names()) >= RUN_TABLES


def test_downgrading_to_the_first_revision_drops_the_tables_and_triggers_and_keeps_watched_products(
    engine: Engine,
) -> None:
    upgrade_database(engine)
    watched = SqliteWatchedProductRepository(engine)
    entry = WatchedProduct(uuid7(), datetime(2026, 12, 27, 11, 0, tzinfo=UTC))
    watched.watch(entry)
    runs = SqliteMonitoringRunRepository(engine)
    run = MonitoringRun.due(Trigger.SCHEDULED, sao_paulo(27, 11)).started(sao_paulo(27, 11, 0, 5))
    runs.add(run)
    runs.save(run.finish(sao_paulo(27, 12), (completed_source(),)))

    migrate(engine, "monitoring_0001", down=True)

    assert not RUN_TABLES & set(inspect(engine).get_table_names())
    assert not RUN_TRIGGERS & names_in_schema(engine, "trigger")
    assert "ix_monitoring_runs_due_at" not in names_in_schema(engine, "index")
    assert "monitoring_0001" in revisions_of(engine)
    assert "watched_products" in inspect(engine).get_table_names()
    assert watched.list_all() == (entry,)


def test_the_run_tables_can_come_back_after_a_downgrade(engine: Engine) -> None:
    upgrade_database(engine)
    migrate(engine, "monitoring_0001", down=True)

    upgrade_database(engine)

    runs = SqliteMonitoringRunRepository(engine)
    run = MonitoringRun.due(Trigger.MANUAL, sao_paulo(27, 11)).started(sao_paulo(27, 11))
    runs.add(run)
    assert runs.get(run.run_id) == run
    assert names_in_schema(engine, "trigger") >= RUN_TRIGGERS


def test_the_branch_downgrade_removes_both_revisions_cleanly(engine: Engine) -> None:
    upgrade_database(engine)

    migrate(engine, "monitoring@base", down=True)

    assert not RUN_TABLES & set(inspect(engine).get_table_names())
    assert "watched_products" not in inspect(engine).get_table_names()
    assert not {"monitoring_0001", "monitoring_0002"} & revisions_of(engine)
    assert not RUN_TRIGGERS & names_in_schema(engine, "trigger")


def test_the_schema_has_no_foreign_key_to_another_branch(engine: Engine) -> None:
    upgrade_database(engine)

    for table in RUN_TABLES:
        targets = {key["referred_table"] for key in inspect(engine).get_foreign_keys(table)}
        assert targets <= RUN_TABLES
