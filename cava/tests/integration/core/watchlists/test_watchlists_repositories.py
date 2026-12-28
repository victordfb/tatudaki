"""One contract for the in-memory and the SQLite watchlist and list-reference repositories."""

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import pytest

from cava.app.database import create_database_engine, upgrade_database
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.watchlists.application.ports.list_reference_repository import ListReferenceRepository
from cava.core.watchlists.application.ports.watchlist_repository import WatchlistRepository
from cava.core.watchlists.domain.list_reference import ListReference, ReferenceKind
from cava.core.watchlists.domain.watchlist_item import WatchlistItem
from cava.core.watchlists.infrastructure.in_memory import InMemoryListReferenceRepository, InMemoryWatchlistRepository
from cava.core.watchlists.infrastructure.persistence.sqlite_list_reference_repository import (
    SqliteListReferenceRepository,
)
from cava.core.watchlists.infrastructure.persistence.sqlite_watchlist_repository import SqliteWatchlistRepository
from tests.monitoring_world import sao_paulo

ONE, TWO, THREE = UUID(int=1), UUID(int=2), UUID(int=3)


def sqlite_items(folder: Path) -> WatchlistRepository:
    engine = create_database_engine(folder / "cava.db")
    upgrade_database(engine)
    return SqliteWatchlistRepository(engine)


def sqlite_references(folder: Path) -> ListReferenceRepository:
    engine = create_database_engine(folder / "cava.db")
    upgrade_database(engine)
    return SqliteListReferenceRepository(engine)


@pytest.fixture(params=[lambda _: InMemoryWatchlistRepository(), sqlite_items], ids=["in-memory", "sqlite"])
def items(request: pytest.FixtureRequest, tmp_path: Path) -> WatchlistRepository:
    factory: Callable[[Path], WatchlistRepository] = request.param
    return factory(tmp_path)


@pytest.fixture(params=[lambda _: InMemoryListReferenceRepository(), sqlite_references], ids=["in-memory", "sqlite"])
def references(request: pytest.FixtureRequest, tmp_path: Path) -> ListReferenceRepository:
    factory: Callable[[Path], ListReferenceRepository] = request.param
    return factory(tmp_path)


def an_item(product_id: UUID = ONE, target: str | None = "3500.00", added_at: datetime | None = None) -> WatchlistItem:
    return WatchlistItem(product_id, None if target is None else Money.of(target), added_at or sao_paulo(28, 8))


def a_reference(
    list_id: UUID = ONE, total: str = "10000.00", kind: ReferenceKind = ReferenceKind.ALERTED
) -> ListReference:
    return ListReference(list_id, Money.of(total), kind, sao_paulo(28, 9, 30, 15), TWO)


class TestWatchlist:
    def test_an_item_is_read_back_equal_with_and_without_target(self, items: WatchlistRepository) -> None:
        with_target, without = an_item(ONE, "3499.90"), an_item(TWO, None)

        assert items.add(with_target) is True
        assert items.add(without) is True

        assert items.get(ONE) == with_target
        assert items.get(TWO) == without

    def test_an_unknown_product_is_none(self, items: WatchlistRepository) -> None:
        assert items.get(ONE) is None

    def test_adding_a_product_twice_is_refused_and_keeps_the_first(self, items: WatchlistRepository) -> None:
        first = an_item(ONE, "3500.00")
        items.add(first)

        assert items.add(an_item(ONE, "1.00", sao_paulo(29, 8))) is False

        assert items.get(ONE) == first
        assert len(items.list_all()) == 1

    def test_the_target_is_changed_cleared_and_set_again(self, items: WatchlistRepository) -> None:
        items.add(an_item(ONE, "3500.00"))

        assert items.set_target(ONE, Money.of("3000.00")) is True
        assert items.get(ONE) == an_item(ONE, "3000.00")
        assert items.set_target(ONE, None) is True
        assert items.get(ONE) == an_item(ONE, None)
        assert items.set_target(ONE, Money.of("1.00")) is True
        assert items.get(ONE) == an_item(ONE, "1.00")

    def test_setting_the_target_of_an_unknown_product_is_false_and_stores_nothing(
        self, items: WatchlistRepository
    ) -> None:
        assert items.set_target(ONE, Money.of("1.00")) is False
        assert items.list_all() == ()

    def test_removing_deletes_the_item_and_a_second_removal_is_false(self, items: WatchlistRepository) -> None:
        items.add(an_item(ONE))
        items.add(an_item(TWO))

        assert items.remove(ONE) is True
        assert items.remove(ONE) is False

        assert [item.product_id for item in items.list_all()] == [TWO]

    def test_a_removed_product_can_be_added_again(self, items: WatchlistRepository) -> None:
        items.add(an_item(ONE))
        items.remove(ONE)

        assert items.add(an_item(ONE, None)) is True

    def test_the_list_is_ordered_by_added_instant_then_product_id(self, items: WatchlistRepository) -> None:
        items.add(an_item(THREE, added_at=sao_paulo(28, 9)))
        items.add(an_item(TWO, added_at=sao_paulo(28, 8)))
        items.add(an_item(ONE, added_at=sao_paulo(28, 8)))

        assert [item.product_id for item in items.list_all()] == [ONE, TWO, THREE]

    def test_the_order_is_by_instant_not_by_the_stored_text(self, items: WatchlistRepository) -> None:
        later_in_utc = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)  # 09:00 in Sao Paulo
        items.add(an_item(ONE, added_at=later_in_utc))
        items.add(an_item(TWO, added_at=sao_paulo(28, 8, 30)))

        assert [item.product_id for item in items.list_all()] == [TWO, ONE]

    def test_the_instants_come_back_aware_in_the_business_time_zone(self, items: WatchlistRepository) -> None:
        items.add(an_item(ONE, added_at=datetime(2026, 12, 28, 11, 0, 0, 123456, tzinfo=UTC)))

        stored = items.get(ONE)

        assert stored is not None
        assert stored.added_at.tzinfo is BUSINESS_TIME_ZONE
        assert stored.added_at == datetime(2026, 12, 28, 11, 0, 0, 123456, tzinfo=UTC)

    def test_the_target_keeps_its_exact_decimal(self, items: WatchlistRepository) -> None:
        items.add(an_item(ONE, "3499.90"))

        stored = items.get(ONE)

        assert stored is not None
        assert stored.target_price is not None
        assert str(stored.target_price.amount) == "3499.90"

    def test_an_empty_watchlist_lists_nothing(self, items: WatchlistRepository) -> None:
        assert items.list_all() == ()


class TestListReferences:
    def test_a_reference_is_read_back_equal(self, references: ListReferenceRepository) -> None:
        reference = a_reference(kind=ReferenceKind.FIRST_PLAN)

        references.save(reference)

        assert references.get(ONE) == reference

    def test_an_unknown_list_has_no_reference(self, references: ListReferenceRepository) -> None:
        assert references.get(ONE) is None

    def test_saving_again_replaces_the_reference_of_the_list(self, references: ListReferenceRepository) -> None:
        references.save(a_reference(total="10000.00", kind=ReferenceKind.FIRST_PLAN))
        replacement = a_reference(total="9650.00", kind=ReferenceKind.ALERTED)

        references.save(replacement)

        assert references.get(ONE) == replacement
        assert references.list_all() == (replacement,)

    def test_each_list_has_its_own_reference_and_the_list_is_ordered_by_id(
        self, references: ListReferenceRepository
    ) -> None:
        references.save(a_reference(TWO, "2.00"))
        references.save(a_reference(ONE, "1.00"))

        assert [r.shopping_list_id for r in references.list_all()] == [ONE, TWO]
        assert references.get(TWO) == a_reference(TWO, "2.00")

    def test_the_instant_and_the_decimal_survive(self, references: ListReferenceRepository) -> None:
        references.save(a_reference(total="9650.00"))

        stored = references.get(ONE)

        assert stored is not None
        assert str(stored.total.amount) == "9650.00"
        assert stored.set_at == sao_paulo(28, 9, 30, 15)
        assert stored.set_at.tzinfo is BUSINESS_TIME_ZONE
        assert stored.source_plan_id == TWO
