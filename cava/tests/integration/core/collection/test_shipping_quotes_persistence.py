import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

import cava.app.database as database
from cava.app.database import MIGRATION_VERSION_LOCATIONS, create_database_engine, upgrade_database
from cava.core.collection.domain.listing_details import ListingKey
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.domain.shipping_quote_validity import BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.persistence.sqlite_shipping_quote_repository import (
    SqliteShippingQuoteRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

KABUM, PICHAU = SourceId("kabum"), SourceId("pichau")
CEP, OTHER_CEP = Cep("70000001"), Cep("70100000")
NOON = datetime(2026, 12, 20, 12, 0, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    return create_database_engine(tmp_path / "cava.db")


@pytest.fixture
def quotes(engine: Engine) -> SqliteShippingQuoteRepository:
    upgrade_database(engine)
    return SqliteShippingQuoteRepository(engine)


def migrate(engine: Engine, revision: str, *, down: bool = False) -> None:
    config = Config()
    config.set_main_option("script_location", str(Path(database.__file__).parent / "migrations"))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", os.pathsep.join(MIGRATION_VERSION_LOCATIONS))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        (command.downgrade if down else command.upgrade)(config, revision)


def basket(*lines: tuple[str, int]) -> BasketKey:
    return BasketKey.of(
        BasketItem(ListingKey(KABUM, "kabum", external_id), quantity, f"https://kabum.example/{external_id}")
        for external_id, quantity in lines
    )


RYZEN_X3, RYZEN_X2 = basket(("ryzen", 3)), basket(("ryzen", 2))


def quote(
    fee: str = "39.90",
    days: int | None = 4,
    at: datetime = NOON,
    *,
    source: SourceId = KABUM,
    cep: Cep = CEP,
    key: BasketKey = RYZEN_X3,
) -> StoredShippingQuote:
    return StoredShippingQuote(source, cep, key, Money.of(fee), days, at)


# Migration


def test_the_migration_creates_the_table_with_its_columns_and_index(engine: Engine) -> None:
    migrate(engine, "collection_0003")

    columns = {column["name"]: column for column in inspect(engine).get_columns("shipping_quotes")}
    assert list(columns) == ["quote_id", "source_id", "cep", "basket", "fee", "delivery_business_days", "quoted_at"]
    assert columns["delivery_business_days"]["nullable"]
    assert not any(columns[name]["nullable"] for name in columns if name != "delivery_business_days")
    [index] = inspect(engine).get_indexes("shipping_quotes")
    assert index["column_names"] == ["source_id", "cep", "basket", "quoted_at"]


def test_the_new_migration_follows_collection_0002_and_is_the_collection_head() -> None:
    from cava.core.collection.infrastructure.persistence.migrations import (
        collection_0003_create_shipping_quotes as migration,
    )

    assert migration.revision == "collection_0003"
    assert migration.down_revision == "collection_0002"


def test_upgrading_adds_the_table_and_downgrading_removes_only_it(engine: Engine) -> None:
    migrate(engine, "collection_0002")
    before = set(inspect(engine).get_table_names())
    assert "shipping_quotes" not in before

    migrate(engine, "collection_0003")
    assert set(inspect(engine).get_table_names()) == before | {"shipping_quotes"}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all() == [
            "collection_0003"
        ]

    migrate(engine, "collection_0002", down=True)
    assert set(inspect(engine).get_table_names()) == before


def test_the_quotes_are_lost_only_with_the_downgrade_and_the_other_tables_are_kept(engine: Engine) -> None:
    upgrade_database(engine)
    SqliteShippingQuoteRepository(engine).add(quote())

    migrate(engine, "collection_0002", down=True)
    migrate(engine, "collection_0003")

    assert SqliteShippingQuoteRepository(engine).newest_for(KABUM, CEP, RYZEN_X3) is None


# Repository


def test_a_quote_round_trips_with_money_days_and_time(quotes: SqliteShippingQuoteRepository) -> None:
    stored = quote("1234.56", 7, datetime(2026, 12, 20, 12, 34, 56, 789000, tzinfo=BUSINESS_TIME_ZONE))

    quotes.add(stored)

    assert quotes.newest_for(KABUM, CEP, RYZEN_X3) == stored


def test_a_free_quote_without_days_round_trips(quotes: SqliteShippingQuoteRepository) -> None:
    stored = quote("0.00", None)

    quotes.add(stored)

    found = quotes.newest_for(KABUM, CEP, RYZEN_X3)
    assert found == stored
    assert found is not None
    assert found.delivery_business_days is None
    assert found.fee == Money.zero()


def test_a_time_given_in_utc_comes_back_as_the_same_instant(quotes: SqliteShippingQuoteRepository) -> None:
    instant = datetime(2026, 12, 20, 15, 0, tzinfo=UTC)

    quotes.add(quote(at=instant))

    found = quotes.newest_for(KABUM, CEP, RYZEN_X3)
    assert found is not None
    assert found.quoted_at == instant
    assert found.quoted_at.utcoffset() == instant.astimezone(BUSINESS_TIME_ZONE).utcoffset()


def test_nothing_is_found_for_an_empty_store(quotes: SqliteShippingQuoteRepository) -> None:
    assert quotes.newest_for(KABUM, CEP, RYZEN_X3) is None


def test_the_newest_of_two_quotes_for_the_same_key_is_returned(quotes: SqliteShippingQuoteRepository) -> None:
    quotes.add(quote("59.90", at=NOON))
    quotes.add(quote("39.90", at=NOON + timedelta(hours=3)))
    quotes.add(quote("49.90", at=NOON - timedelta(hours=3)))

    found = quotes.newest_for(KABUM, CEP, RYZEN_X3)

    assert found is not None
    assert found.fee == Money.of("39.90")


def test_the_newest_is_found_in_whatever_order_the_quotes_were_added(quotes: SqliteShippingQuoteRepository) -> None:
    quotes.add(quote("39.90", at=NOON + timedelta(hours=3)))
    quotes.add(quote("59.90", at=NOON))

    found = quotes.newest_for(KABUM, CEP, RYZEN_X3)

    assert found is not None
    assert found.fee == Money.of("39.90")


def test_a_quote_for_another_cep_is_never_returned(quotes: SqliteShippingQuoteRepository) -> None:
    quotes.add(quote(cep=CEP))

    assert quotes.newest_for(KABUM, OTHER_CEP, RYZEN_X3) is None


def test_a_quote_for_another_basket_is_never_returned(quotes: SqliteShippingQuoteRepository) -> None:
    quotes.add(quote(key=RYZEN_X3))

    assert quotes.newest_for(KABUM, CEP, RYZEN_X2) is None
    assert quotes.newest_for(KABUM, CEP, basket(("ryzen", 3), ("ssd", 1))) is None


def test_a_quote_of_another_source_is_never_returned(quotes: SqliteShippingQuoteRepository) -> None:
    quotes.add(quote(source=KABUM))

    assert quotes.newest_for(PICHAU, CEP, RYZEN_X3) is None


def test_the_same_items_in_another_order_find_the_quote(quotes: SqliteShippingQuoteRepository) -> None:
    quotes.add(quote(key=basket(("a", 1), ("b", 2))))

    assert quotes.newest_for(KABUM, CEP, basket(("b", 2), ("a", 1))) is not None


def test_quotes_of_different_keys_do_not_mix(quotes: SqliteShippingQuoteRepository) -> None:
    quotes.add(quote("10.00", key=RYZEN_X3))
    quotes.add(quote("20.00", key=RYZEN_X2))
    quotes.add(quote("30.00", cep=OTHER_CEP))
    quotes.add(quote("40.00", source=PICHAU))

    fees = [
        found.fee
        for found in (
            quotes.newest_for(KABUM, CEP, RYZEN_X3),
            quotes.newest_for(KABUM, CEP, RYZEN_X2),
            quotes.newest_for(KABUM, OTHER_CEP, RYZEN_X3),
            quotes.newest_for(PICHAU, CEP, RYZEN_X3),
        )
        if found is not None
    ]
    assert fees == [Money.of(amount) for amount in ("10.00", "20.00", "30.00", "40.00")]


def test_an_old_quote_is_still_returned_because_validity_is_decided_by_the_caller(
    quotes: SqliteShippingQuoteRepository,
) -> None:
    quotes.add(quote(at=NOON - timedelta(days=30)))

    assert quotes.newest_for(KABUM, CEP, RYZEN_X3) is not None


def test_rows_are_only_added_and_the_history_is_kept(engine: Engine, quotes: SqliteShippingQuoteRepository) -> None:
    for step in range(3):
        quotes.add(quote(at=NOON + timedelta(minutes=step)))

    with engine.connect() as connection:
        rows = connection.execute(text("SELECT quote_id FROM shipping_quotes")).scalars().all()
    assert len(rows) == len(set(rows)) == 3


def test_names_with_quotes_and_accents_in_a_basket_are_stored_and_found(quotes: SqliteShippingQuoteRepository) -> None:
    key = BasketKey.of([BasketItem(ListingKey(KABUM, 'Loja "A" ção', "ssd, 1TB's"), 2, "https://kabum.example/ssd")])
    quotes.add(quote(key=key))

    assert quotes.newest_for(KABUM, CEP, key) is not None
