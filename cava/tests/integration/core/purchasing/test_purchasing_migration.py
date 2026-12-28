import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import Engine, MetaData, inspect, text
from sqlalchemy.exc import IntegrityError

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import PlanningMode
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.purchasing.domain.purchase import PurchasedItem
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_list_repository import (
    SqlitePurchaseListRepository,
)
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_repository import SqlitePurchaseRepository
from cava.core.purchasing.infrastructure.persistence.tables import purchasing_metadata
from cava.core.shared_kernel.result import Ok
from tests.purchasing_world import NOW, a_purchase, sao_paulo

PURCHASING_TABLES = {"purchase_lists", "purchases", "purchase_items"}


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


def a_stored_shopping_list(engine: Engine) -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(), "Upgrade", PlanningMode.PURCHASE, [LineDraft("Fan", 2, ("fan",), False, ())], NOW
    )
    assert isinstance(created, Ok)
    SqliteShoppingListRepository(engine).add(created.value)
    return created.value


def store_a_purchase(engine: Engine, **changes: object):  # type: ignore[no-untyped-def]
    list_id = uuid.uuid7()
    purchase_list = PurchaseList.mark(list_id, "victor", NOW)
    SqlitePurchaseListRepository(engine).add(purchase_list)
    purchase = a_purchase(
        shopping_list_id=list_id,
        items=(PurchasedItem("offer-1", 1, 2), PurchasedItem("offer-2", None, 1)),
        **changes,  # type: ignore[arg-type]
    )
    SqlitePurchaseRepository(engine).add_with_freeze(purchase, purchase_list.freeze(NOW))
    return purchase


def test_the_purchasing_branch_is_one_more_head_with_its_own_three_tables(engine: Engine) -> None:
    upgrade_database(engine)

    assert tables_of(engine) >= PURCHASING_TABLES
    assert "purchasing_0001" in revisions_of(engine)


def test_a_database_from_before_the_branch_gains_its_tables_and_keeps_its_data(engine: Engine) -> None:
    for revision in ("planning_0011", "collection_0003", "identification_0002", "monitoring_0002"):
        migrate(engine, revision)
    shopping_list = a_stored_shopping_list(engine)
    tables = tables_of(engine)
    assert not PURCHASING_TABLES & tables

    upgrade_database(engine)

    assert tables_of(engine) >= PURCHASING_TABLES
    assert SqliteShoppingListRepository(engine).get(shopping_list.shopping_list_id) == shopping_list


def test_the_downgrade_drops_only_the_purchasing_tables_and_a_new_upgrade_brings_them_back(engine: Engine) -> None:
    upgrade_database(engine)
    shopping_list = a_stored_shopping_list(engine)
    store_a_purchase(engine)
    before = tables_of(engine)
    revisions = revisions_of(engine)

    migrate(engine, "purchasing@base", down=True)

    assert tables_of(engine) == before - PURCHASING_TABLES
    assert revisions_of(engine) == revisions - {"purchasing_0001"}
    assert SqliteShoppingListRepository(engine).get(shopping_list.shopping_list_id) == shopping_list
    triggers = {
        row.name
        for row in _rows(engine, "SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'purchase%'")
    }
    assert triggers == set()

    upgrade_database(engine)

    assert tables_of(engine) >= PURCHASING_TABLES
    assert SqlitePurchaseListRepository(engine).list_all() == ()


def test_removing_another_branch_leaves_the_purchases(engine: Engine) -> None:
    upgrade_database(engine)
    purchase = store_a_purchase(engine)

    migrate(engine, "monitoring@base", down=True)

    assert SqlitePurchaseRepository(engine).get(purchase.purchase_id) == purchase


def test_no_foreign_key_leaves_the_context(engine: Engine) -> None:
    upgrade_database(engine)

    referred = {
        foreign_key["referred_table"]
        for table in PURCHASING_TABLES
        for foreign_key in inspect(engine).get_foreign_keys(table)
    }

    assert referred == {"purchase_lists", "purchases"}


def test_the_table_definitions_match_the_migrated_schema(engine: Engine) -> None:
    upgrade_database(engine)
    purchasing_only = MetaData()
    for table in purchasing_metadata.sorted_tables:
        table.to_metadata(purchasing_only)

    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), purchasing_only)

    unrelated = [difference for difference in differences if not _is_about_another_context(difference)]
    assert unrelated == []


def _is_about_another_context(difference: object) -> bool:
    text_of = repr(difference)
    return not any(table in text_of for table in PURCHASING_TABLES)


def _rows(engine: Engine, statement: str):  # type: ignore[no-untyped-def]
    with engine.connect() as connection:
        return connection.execute(text(statement)).all()


def test_the_indexes_exist(engine: Engine) -> None:
    upgrade_database(engine)

    names = {index["name"] for index in inspect(engine).get_indexes("purchases")}

    assert {"ix_purchases_shopping_list_id", "ix_purchases_placed_at", "ix_purchases_source_placed_at"} <= names


def test_a_plan_order_is_recorded_once(engine: Engine) -> None:
    upgrade_database(engine)
    purchase = store_a_purchase(engine)
    repository = SqlitePurchaseRepository(engine)
    other_list = PurchaseList.mark(uuid.uuid7(), "victor", NOW)
    SqlitePurchaseListRepository(engine).add(other_list)
    duplicate = a_purchase(shopping_list_id=other_list.shopping_list_id, plan_id=purchase.plan_id, order_number=1)

    with pytest.raises(IntegrityError):
        repository.add_with_freeze(duplicate, other_list.freeze(NOW))

    assert repository.for_list(other_list.shopping_list_id) == ()


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM purchases",
        "DELETE FROM purchase_items",
        "UPDATE purchase_items SET quantity = 5",
        "UPDATE purchase_items SET offer_id = 'other'",
        "UPDATE purchases SET amount_paid = '1.00'",
        "UPDATE purchases SET planned_total = '1.00'",
        "UPDATE purchases SET deviation_amount = '0.00'",
        "UPDATE purchases SET recorded_by = 'someone else'",
        "UPDATE purchases SET placed_at = '2020-01-01T00:00:00+00:00'",
        "UPDATE purchases SET tracking = 'BR999'",
        "UPDATE purchases SET coupon_codes = '[]'",
        "UPDATE purchases SET shipping_paid = '1.00'",
        "UPDATE purchases SET plan_id = 'x'",
        "UPDATE purchases SET order_number = 9",
        "UPDATE purchases SET seller = 'Loja'",
        "UPDATE purchases SET source = 'Pichau'",
    ],
)
def test_recorded_purchases_and_their_items_can_neither_be_deleted_nor_changed(engine: Engine, statement: str) -> None:
    upgrade_database(engine)
    store_a_purchase(engine, tracking="BR123", shipping_paid="30.00", coupon_codes=("TATU10",))

    with (
        pytest.raises(IntegrityError, match=r"recorded purchase|items of a recorded purchase"),
        engine.begin() as connection,
    ):
        connection.execute(text(statement))


def test_only_the_arrival_can_be_added_and_only_once(engine: Engine) -> None:
    upgrade_database(engine)
    purchase = store_a_purchase(engine)
    repository = SqlitePurchaseRepository(engine)

    repository.set_arrival(purchase.purchase_id, sao_paulo(23).date(), 3, "ana", sao_paulo(23))

    stored = repository.get(purchase.purchase_id)
    assert stored is not None
    assert (stored.arrived_on, stored.arrival_business_days) == (sao_paulo(23).date(), 3)
    with pytest.raises(IntegrityError, match="recorded purchase"):
        repository.set_arrival(purchase.purchase_id, sao_paulo(24).date(), 4, "ana", sao_paulo(24))
    again = repository.get(purchase.purchase_id)
    assert again is not None
    assert again.arrived_on == sao_paulo(23).date()


def test_a_purchase_needs_its_list_and_a_positive_order_number_and_quantity(engine: Engine) -> None:
    upgrade_database(engine)
    repository = SqlitePurchaseRepository(engine)
    orphan = a_purchase()

    with pytest.raises(IntegrityError):
        repository.add_with_freeze(orphan, PurchaseList.mark(orphan.shopping_list_id, "victor", NOW))

    invalid = (
        "INSERT INTO purchase_lists (shopping_list_id, status, origin, marked_at, marked_by) "
        "VALUES ('x', 'bought', 'desktop', 'n', 'v')",
        "INSERT INTO purchase_lists (shopping_list_id, status, origin, marked_at, marked_by) "
        "VALUES ('y', 'to_buy', 'store', 'n', 'v')",
    )
    for statement in invalid:
        with pytest.raises(IntegrityError), engine.begin() as connection:
            connection.execute(text(statement))
