import uuid
from collections.abc import Callable, Iterator
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy.exc import IntegrityError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.purchasing.application.ports.purchase_list_repository import PurchaseListRepository
from cava.core.purchasing.application.ports.purchase_repository import PurchaseRepository
from cava.core.purchasing.application.ports.shipping_actuals import RecordedShipping
from cava.core.purchasing.domain.purchase import PurchasedItem, PurchaseId
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.purchasing.infrastructure.in_memory import InMemoryPurchaseListRepository, InMemoryPurchaseRepository
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_list_repository import (
    SqlitePurchaseListRepository,
)
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_repository import SqlitePurchaseRepository
from cava.core.shared_kernel.money import Money
from tests.purchasing_world import NOW, a_purchase, sao_paulo

type Repositories = tuple[PurchaseListRepository, PurchaseRepository]


@pytest.fixture(params=["sqlite", "memory"])
def repositories(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Repositories]:
    if request.param == "memory":
        lists = InMemoryPurchaseListRepository()
        yield lists, InMemoryPurchaseRepository(lists)
        return
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    yield SqlitePurchaseListRepository(engine), SqlitePurchaseRepository(engine)


def marked(lists: PurchaseListRepository) -> PurchaseList:
    purchase_list = PurchaseList.mark(uuid.uuid7(), "victor", NOW)
    lists.add(purchase_list)
    return purchase_list


def storing(repositories: Repositories, purchase_list: PurchaseList, **changes: object):  # type: ignore[no-untyped-def]
    _, purchases = repositories
    purchase = a_purchase(shopping_list_id=purchase_list.shopping_list_id, **changes)  # type: ignore[arg-type]
    purchases.add_with_freeze(purchase, purchase_list.freeze(purchase.recorded_at))
    return purchase


def test_a_purchase_list_is_read_back_equal(repositories: Repositories) -> None:
    lists, _ = repositories
    purchase_list = marked(lists)

    assert lists.get(purchase_list.shopping_list_id) == purchase_list
    assert lists.get(uuid.uuid7()) is None


def test_a_saved_dismissal_is_read_back_with_reason_person_and_time(repositories: Repositories) -> None:
    lists, _ = repositories
    purchase_list = marked(lists)
    dismissed = purchase_list.freeze(sao_paulo(29)).dismiss("comprado fora", "ana", sao_paulo(30))

    lists.save(dismissed)

    assert lists.get(purchase_list.shopping_list_id) == dismissed


def test_saving_a_list_that_was_never_added_fails(repositories: Repositories) -> None:
    lists, _ = repositories

    with pytest.raises(ValueError, match="never added"):
        lists.save(PurchaseList.mark(uuid.uuid7(), "victor", NOW))


def test_adding_a_list_twice_fails(repositories: Repositories) -> None:
    lists, _ = repositories
    purchase_list = marked(lists)

    with pytest.raises((ValueError, IntegrityError)):
        lists.add(purchase_list)


def test_open_lists_are_those_to_buy_frozen_or_not_oldest_marked_first(repositories: Repositories) -> None:
    lists, _ = repositories
    oldest = PurchaseList.mark(uuid.uuid7(), "victor", NOW - timedelta(days=2))
    middle = PurchaseList.mark(uuid.uuid7(), "victor", NOW - timedelta(days=1)).freeze(NOW)
    gone = PurchaseList.mark(uuid.uuid7(), "victor", NOW - timedelta(hours=1))
    newest = PurchaseList.mark(uuid.uuid7(), "victor", NOW)
    for purchase_list in (newest, gone, middle, oldest):
        lists.add(purchase_list)
    lists.save(gone.dismiss("comprado fora", "victor", NOW))

    assert [item.shopping_list_id for item in lists.list_open()] == [
        oldest.shopping_list_id,
        middle.shopping_list_id,
        newest.shopping_list_id,
    ]
    assert [item.shopping_list_id for item in lists.list_all()] == [
        oldest.shopping_list_id,
        middle.shopping_list_id,
        gone.shopping_list_id,
        newest.shopping_list_id,
    ]


def test_a_purchase_is_stored_with_its_items_and_read_back_equal(repositories: Repositories) -> None:
    lists, purchases = repositories
    purchase_list = marked(lists)

    purchase = storing(
        repositories,
        purchase_list,
        items=(PurchasedItem("offer-1", 1, 2), PurchasedItem("offer-2", None, 1)),
        seller="Loja X",
        tracking="BR123",
        shipping_paid="35.00",
        coupon_codes=("TATU10", "FRETE"),
        placed_at=sao_paulo(27, 9, 30),
        recorded_at=sao_paulo(28, 8),
    )

    assert purchases.get(purchase.purchase_id) == purchase
    assert purchases.get(PurchaseId(uuid.uuid7())) is None
    assert purchases.for_plan_order(purchase.plan_id, 1) == purchase
    assert purchases.for_plan_order(purchase.plan_id, 2) is None
    assert purchases.for_plan_order(uuid.uuid7(), 1) is None


def test_the_purchase_and_the_freeze_come_together(repositories: Repositories) -> None:
    lists, _ = repositories
    purchase_list = marked(lists)

    storing(repositories, purchase_list, recorded_at=sao_paulo(28, 8))

    stored = lists.get(purchase_list.shopping_list_id)
    assert stored is not None
    assert stored.frozen_at == sao_paulo(28, 8)


def test_a_second_purchase_keeps_the_first_freeze_time(repositories: Repositories) -> None:
    lists, purchases = repositories
    purchase_list = marked(lists)
    storing(repositories, purchase_list, recorded_at=sao_paulo(28, 8))

    storing(repositories, purchase_list, order_number=2, recorded_at=sao_paulo(29, 8))

    stored = lists.get(purchase_list.shopping_list_id)
    assert stored is not None
    assert stored.frozen_at == sao_paulo(28, 8)
    assert len(purchases.for_list(purchase_list.shopping_list_id)) == 2


def test_nothing_is_stored_when_the_order_was_already_recorded(repositories: Repositories) -> None:
    lists, purchases = repositories
    first = marked(lists)
    other = marked(lists)
    purchase = storing(repositories, first)
    duplicate = a_purchase(shopping_list_id=other.shopping_list_id, plan_id=purchase.plan_id, order_number=1)

    with pytest.raises((ValueError, IntegrityError)):
        purchases.add_with_freeze(duplicate, other.freeze(NOW))

    assert purchases.for_list(other.shopping_list_id) == ()
    stored = lists.get(other.shopping_list_id)
    assert stored is not None
    assert not stored.is_frozen


def test_the_purchases_of_a_list_come_oldest_recorded_first_and_are_isolated(repositories: Repositories) -> None:
    lists, purchases = repositories
    mine, theirs = marked(lists), marked(lists)
    second = storing(repositories, mine, order_number=2, recorded_at=sao_paulo(29))
    first = storing(repositories, mine, order_number=1, recorded_at=sao_paulo(28))
    storing(repositories, theirs)

    assert purchases.for_list(mine.shopping_list_id) == (first, second)
    assert purchases.for_list(uuid.uuid7()) == ()


def test_the_purchases_placed_in_a_period_are_found_inclusive_and_across_lists(repositories: Repositories) -> None:
    lists, purchases = repositories
    one, two = marked(lists), marked(lists)
    since, until = sao_paulo(1), sao_paulo(30)
    before = storing(repositories, one, placed_at=since - timedelta(microseconds=1))
    on_since = storing(repositories, one, order_number=2, placed_at=since)
    inside = storing(repositories, two, placed_at=sao_paulo(15, 11, 30))
    on_until = storing(repositories, two, order_number=2, placed_at=until)
    after = storing(repositories, two, order_number=3, placed_at=until + timedelta(microseconds=1))

    found = purchases.placed_between(since, until)

    assert {purchase.purchase_id for purchase in found} == {
        on_since.purchase_id,
        inside.purchase_id,
        on_until.purchase_id,
    }
    assert before.purchase_id not in {purchase.purchase_id for purchase in found}
    assert after.purchase_id not in {purchase.purchase_id for purchase in found}


def test_the_period_is_compared_as_instants_not_as_wall_clock_text(repositories: Repositories) -> None:
    lists, purchases = repositories
    purchase_list = marked(lists)
    placed = storing(repositories, purchase_list, placed_at=sao_paulo(15, 23, 0))  # 02:00 UTC of the 16th

    assert purchases.placed_between(sao_paulo(15, 22), sao_paulo(15, 23, 30)) == (placed,)
    assert purchases.placed_between(sao_paulo(16, 0), sao_paulo(16, 1)) == ()


def test_the_arrival_is_added_to_the_stored_purchase(repositories: Repositories) -> None:
    lists, purchases = repositories
    purchase = storing(repositories, marked(lists))

    purchases.set_arrival(purchase.purchase_id, sao_paulo(30).date(), 4, " ana ", sao_paulo(30, 12))

    stored = purchases.get(purchase.purchase_id)
    assert stored == purchase.with_arrival(sao_paulo(30).date(), 4, "ana", sao_paulo(30, 12))


def test_the_arrival_of_an_unknown_purchase_fails(repositories: Repositories) -> None:
    _, purchases = repositories

    with pytest.raises(ValueError, match="never recorded"):
        purchases.set_arrival(PurchaseId(uuid.uuid7()), sao_paulo(30).date(), 1, "ana", NOW)


type Actuals = Callable[[str, int], tuple[RecordedShipping, ...]]


def test_the_shipping_actuals_are_the_newest_placed_of_the_source_up_to_the_limit(repositories: Repositories) -> None:
    lists, purchases = repositories
    purchase_list = marked(lists)
    kabum_orders = [("30.00", 2, 20), ("31.00", 3, 22), (None, 4, 24), ("33.00", None, 26)]
    for number, (shipping, days, day) in enumerate(kabum_orders, start=1):
        stored = storing(
            repositories,
            purchase_list,
            order_number=number,
            placed_at=sao_paulo(day, 9),
            shipping_paid=shipping,
        )
        if days is not None:
            purchases.set_arrival(stored.purchase_id, stored.placed_at.date(), days, "ana", NOW)
    storing(repositories, purchase_list, order_number=9, source="Pichau", placed_at=sao_paulo(27), shipping_paid="1.00")
    actuals: Actuals = purchases.recent  # type: ignore[attr-defined]

    assert actuals("Kabum", 3) == (
        RecordedShipping(Money.of("33.00"), None),
        RecordedShipping(None, 4),
        RecordedShipping(Money.of("31.00"), 3),
    )
    assert len(actuals("Kabum", 10)) == 4
    assert actuals("Pichau", 5) == (RecordedShipping(Money.of("1.00"), None),)
    assert actuals("Terabyte", 5) == ()
