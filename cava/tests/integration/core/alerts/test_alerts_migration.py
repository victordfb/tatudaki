import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import IntegrityError

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.alerts.infrastructure.persistence.sqlite_alert_repository import SqliteAlertRepository
from tests.alerts_world import an_alert

ALERTS_TABLES = {"alerts", "alert_deliveries"}
INSERT_ALERT = (
    "INSERT INTO alerts (id, type, subject, title, payload, raised_at, cleared_at) "
    "VALUES (:id, :type, :subject, 't', '{}', '2026-12-28T12:00:00+00:00', :cleared_at)"
)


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


def tables_of(engine: Engine) -> set[str]:
    return set(inspect(engine).get_table_names())


def revisions_of(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())


def insert(
    engine: Engine, alert_id: str, subject: str = "pichau", cleared_at: str | None = None, kind: str = "k"
) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(INSERT_ALERT), {"id": alert_id, "type": kind, "subject": subject, "cleared_at": cleared_at}
        )


def test_the_alerts_branch_is_in_the_version_locations() -> None:
    assert any(
        Path(location).name == "migrations" and "alerts" in Path(location).parts
        for location in MIGRATION_VERSION_LOCATIONS
    )


def test_the_branch_alone_creates_and_drops_its_two_tables_and_nothing_else(engine: Engine) -> None:
    migrate(engine, "alerts@head")

    assert tables_of(engine) == ALERTS_TABLES | {"alembic_version"}
    assert revisions_of(engine) == {"alerts_0001"}

    migrate(engine, "alerts@base", down=True)

    assert tables_of(engine) == {"alembic_version"}
    assert revisions_of(engine) == set()


def test_the_branch_is_independent_of_the_other_branches(engine: Engine) -> None:
    upgrade_database(engine)
    before = tables_of(engine)

    migrate(engine, "alerts@base", down=True)

    assert tables_of(engine) == before - ALERTS_TABLES
    assert "alerts_0001" not in revisions_of(engine)
    assert {"planning_0011", "collection_0003", "monitoring_0002"} <= revisions_of(engine)

    upgrade_database(engine)

    assert tables_of(engine) >= ALERTS_TABLES


def test_the_stored_alerts_are_lost_on_downgrade_and_upgrade_again_starts_empty(engine: Engine) -> None:
    upgrade_database(engine)
    SqliteAlertRepository(engine).add_if_none_open(an_alert())

    migrate(engine, "alerts@base", down=True)
    upgrade_database(engine)

    assert SqliteAlertRepository(engine).list_recent(False, 10) == ()


def test_a_second_open_alert_for_the_same_type_and_subject_is_rejected_by_the_database(engine: Engine) -> None:
    upgrade_database(engine)
    insert(engine, "1")

    with pytest.raises(IntegrityError):
        insert(engine, "2")


def test_a_cleared_alert_does_not_block_a_new_open_one_and_cleared_ones_can_repeat(engine: Engine) -> None:
    upgrade_database(engine)
    insert(engine, "1", cleared_at="2026-12-28T13:00:00+00:00")
    insert(engine, "2", cleared_at="2026-12-28T14:00:00+00:00")

    insert(engine, "3")

    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM alerts")).scalar_one() == 3


def test_open_alerts_of_another_subject_or_type_do_not_conflict(engine: Engine) -> None:
    upgrade_database(engine)

    insert(engine, "1", subject="pichau")
    insert(engine, "2", subject="kabum")
    insert(engine, "3", subject="pichau", kind="other")


def test_the_partial_unique_index_and_the_time_index_exist(engine: Engine) -> None:
    upgrade_database(engine)

    indexes = {index["name"]: index for index in inspect(engine).get_indexes("alerts")}

    assert indexes["ux_alerts_one_open"]["unique"] == 1
    assert indexes["ux_alerts_one_open"]["column_names"] == ["type", "subject"]
    assert "ix_alerts_raised_at" in indexes
    with engine.connect() as connection:
        sql = connection.execute(text("SELECT sql FROM sqlite_master WHERE name = 'ux_alerts_one_open'")).scalar_one()
    assert "cleared_at IS NULL" in sql


def test_a_delivery_status_other_than_sent_or_failed_is_rejected(engine: Engine) -> None:
    upgrade_database(engine)
    insert(engine, "1")
    statement = "INSERT INTO alert_deliveries VALUES ('1', 'windows', :status, NULL, '2026-12-28T12:00:00+00:00')"

    with engine.begin() as connection:
        connection.execute(text(statement), {"status": "sent"})
    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(text(statement.replace("'windows'", "'other'")), {"status": "pending"})


def test_a_delivery_needs_its_alert(engine: Engine) -> None:
    upgrade_database(engine)

    with pytest.raises(IntegrityError), engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO alert_deliveries VALUES ('missing', 'windows', 'sent', NULL, '2026-12-28T12:00:00+00:00')"
            )
        )
