import json
import shutil
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

import cava.app.database as database
from cava.app.app_paths import AppPaths
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.app.desktop_launch import build_desktop_runtime
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.shared_kernel.result import Ok
from tests.desktop_world import a_clock

EARLIER_TARGETS = ("planning_0011", "collection_0002", "identification_0001", "monitoring_0001", "discounts_0001")
LATER_TABLES = {"alerts", "alert_deliveries", "watchlist_items", "list_references"}


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return create_database_engine(tmp_path / "cava.db")


def tables(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).scalars())


def versions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())


def save_three_lists(engine: Engine) -> None:
    with engine.begin() as connection:
        for number in (1, 2, 3):
            connection.execute(
                text("INSERT INTO shopping_lists (id, name, mode, created_at) VALUES (:id, :name, 'purchase', :at)"),
                {"id": f"list-{number}", "name": f"Lista {number}", "at": "2026-12-01T10:00:00+00:00"},
            )


def test_a_database_at_an_earlier_revision_set_keeps_its_three_lists_through_the_upgrade(engine: Engine) -> None:
    for target in EARLIER_TARGETS:
        upgrade_database(engine, target)
    assert LATER_TABLES.isdisjoint(tables(engine))
    assert "planning_0011" in versions(engine)
    save_three_lists(engine)

    upgrade_database(engine)

    with engine.connect() as connection:
        names = set(connection.execute(text("SELECT name FROM shopping_lists")).scalars())
    assert names == {"Lista 1", "Lista 2", "Lista 3"}
    assert tables(engine) >= LATER_TABLES
    assert "planning_0012" in versions(engine)


def test_an_upgrade_that_changes_nothing_keeps_the_lists_too(engine: Engine) -> None:
    upgrade_database(engine)
    save_three_lists(engine)

    upgrade_database(engine)

    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM shopping_lists")).scalar_one() == 3


def test_upgrade_database_defaults_to_every_head(engine: Engine) -> None:
    upgrade_database(engine)

    assert versions(engine) == database.migration_heads()


def test_a_restart_of_the_runtime_keeps_the_lists_and_does_not_fail(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path / "cava")
    first = build_desktop_runtime(paths, clock=a_clock(), platform="linux", operator="victor", frozen=False)
    for name in ("A", "B", "C"):
        created = first.mediator.send(CreateBuyPlan(name, (ShoppingListLine("Fan", 1, ("fan",)),)))
        assert isinstance(created, Ok)

    second = build_desktop_runtime(paths, clock=a_clock(), platform="linux", operator="victor", frozen=False)

    listed = second.mediator.send(ListPlans())
    assert isinstance(listed, Ok)
    assert len(listed.value) == 3


def test_the_migrations_run_from_a_copied_tree_under_a_path_with_spaces_and_accents(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stands in for the PyInstaller layout, where the folders sit under `_internal` at the same relative paths."""
    src = Path(database.__file__).parents[2]
    copy = tmp_path / "Programa João" / "_internal"
    folders = []
    for location in MIGRATION_VERSION_LOCATIONS:
        relative = Path(location).relative_to(src)
        shutil.copytree(location, copy / relative, ignore=shutil.ignore_patterns("__pycache__"))
        folders.append(str(copy / relative))
    environment = copy / "cava" / "app" / "migrations"
    shutil.copytree(src / "cava" / "app" / "migrations", environment, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setattr(database, "MIGRATION_VERSION_LOCATIONS", tuple(folders))
    monkeypatch.setattr(database, "_ALEMBIC_ENVIRONMENT", environment)
    (tmp_path / "dados").mkdir()
    engine = create_database_engine(tmp_path / "dados" / "cava.db")

    upgrade_database(engine)

    assert versions(engine) == database.migration_heads()
    assert "shopping_lists" in tables(engine)
    engine.dispose()


def test_building_the_runtime_leaves_the_three_settings_files_byte_for_byte(tmp_path: Path) -> None:
    paths = AppPaths(tmp_path)
    paths.data_directory.mkdir(parents=True, exist_ok=True)
    paths.shipping_settings.write_bytes(
        json.dumps({"workshop_cep": "", "rules": [], "estimates": []}, indent=4).encode("utf-8")
    )
    paths.monitoring_settings.write_bytes(b'{"run_times":   ["06:00"]}')
    paths.alert_settings.write_bytes(b'{"enabled_channels": []}\r\n')
    before = {
        path.name: path.read_bytes()
        for path in (paths.shipping_settings, paths.monitoring_settings, paths.alert_settings)
    }

    build_desktop_runtime(paths, clock=a_clock(), platform="linux", operator="victor", frozen=False)
    build_desktop_runtime(paths, clock=a_clock(), platform="linux", operator="victor", frozen=False)

    after = {
        path.name: path.read_bytes()
        for path in (paths.shipping_settings, paths.monitoring_settings, paths.alert_settings)
    }
    assert after == before
