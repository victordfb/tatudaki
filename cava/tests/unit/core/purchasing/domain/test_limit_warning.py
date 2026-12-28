from datetime import timedelta

from cava.core.purchasing.domain.limit_warning import LIMIT_WINDOW, PerCpfLimitWarning, limit_warnings
from cava.core.purchasing.domain.purchase import PurchasedItem
from tests.purchasing_world import NOW, a_purchase

LISTING = "0197aaaa-0000-7000-8000-000000000001"


def bought(offer_id: str = LISTING, quantity: int = 1, days_ago: float = 5):  # type: ignore[no-untyped-def]
    return a_purchase(items=(PurchasedItem(offer_id, 1, quantity),), placed_at=NOW - timedelta(days=days_ago))


def test_the_window_is_thirty_days() -> None:
    assert timedelta(days=30) == LIMIT_WINDOW


def test_a_limited_offer_bought_inside_the_window_gives_one_warning() -> None:
    warnings = limit_warnings({LISTING}, {LISTING: 2}, [bought(quantity=2, days_ago=5)], NOW)

    assert warnings == (PerCpfLimitWarning(LISTING, 2, 2, (NOW - timedelta(days=5)).date()),)


def test_the_boundary_of_thirty_days_is_inclusive_and_a_moment_before_is_outside() -> None:
    on_the_boundary = a_purchase(items=(PurchasedItem(LISTING, 1, 1),), placed_at=NOW - LIMIT_WINDOW)
    just_before = a_purchase(items=(PurchasedItem(LISTING, 1, 1),), placed_at=NOW - LIMIT_WINDOW - timedelta(seconds=1))

    assert len(limit_warnings({LISTING}, {LISTING: 1}, [on_the_boundary], NOW)) == 1
    assert limit_warnings({LISTING}, {LISTING: 1}, [just_before], NOW) == ()


def test_the_instant_under_check_is_inclusive_and_a_later_purchase_does_not_count() -> None:
    at_the_instant = a_purchase(items=(PurchasedItem(LISTING, 1, 1),), placed_at=NOW)
    later = a_purchase(items=(PurchasedItem(LISTING, 1, 1),), placed_at=NOW + timedelta(seconds=1))

    assert len(limit_warnings({LISTING}, {LISTING: 1}, [at_the_instant], NOW)) == 1
    assert limit_warnings({LISTING}, {LISTING: 1}, [later], NOW) == ()


def test_an_offer_without_a_limit_gives_no_warning() -> None:
    assert limit_warnings({LISTING}, {}, [bought()], NOW) == ()


def test_an_offer_nobody_bought_gives_no_warning() -> None:
    assert limit_warnings({LISTING}, {LISTING: 1}, [bought(offer_id="another")], NOW) == ()


def test_units_and_the_latest_date_add_up_over_several_purchases() -> None:
    purchases = [bought(quantity=1, days_ago=20), bought(quantity=3, days_ago=2), bought(quantity=2, days_ago=10)]

    [warning] = limit_warnings({LISTING}, {LISTING: 4}, purchases, NOW)

    assert (warning.units_bought, warning.limit, warning.latest_purchase_on) == (
        6,
        4,
        (NOW - timedelta(days=2)).date(),
    )


def test_warnings_come_ordered_by_offer_id() -> None:
    other = "0197aaaa-0000-7000-8000-000000000002"
    purchases = [
        a_purchase(items=(PurchasedItem(other, 1, 1), PurchasedItem(LISTING, 2, 1)), placed_at=NOW - timedelta(days=1))
    ]

    warnings = limit_warnings({other, LISTING}, {LISTING: 1, other: 1}, purchases, NOW)

    assert [warning.offer_id for warning in warnings] == [LISTING, other]


def test_the_offers_that_are_not_asked_about_do_not_warn() -> None:
    assert limit_warnings(set(), {LISTING: 1}, [bought()], NOW) == ()
