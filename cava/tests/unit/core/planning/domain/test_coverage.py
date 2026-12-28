from datetime import datetime, timedelta

import pytest

from cava.core.planning.domain.coverage import sources_with_fresh_offer
from cava.core.planning.domain.offer import STALE_AFTER, Offer, OfferId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
REGISTERED = ("Kabum", "Pichau", "Terabyte", "Mercado Livre")
P1, P2, OTHER = ProductId("p1"), ProductId("p2"), ProductId("other")
NO_FAILING: frozenset[str] = frozenset()


def an_offer(
    source: str,
    product: ProductId = P1,
    *,
    seen_at: datetime = NOW,
    condition: Condition = Condition.NEW,
    seller: str | None = None,
    stock: int | None = None,
    offer_id: str | None = None,
) -> Offer:
    return Offer(
        OfferId(offer_id or f"{source}-{product.value}-{seller}-{condition}"),
        product,
        OrderGroup(source, seller),
        condition,
        {PaymentMethod.CARD: Money.of("100.00")},  # type: ignore[arg-type]
        stock,
        None,
        seen_at,
        None,
    )


def covering(
    offers: list[Offer],
    products: set[ProductId] | None = None,
    *,
    used_allowed: bool = False,
    failing: frozenset[str] = NO_FAILING,
    registered: tuple[str, ...] = REGISTERED,
) -> tuple[str, ...]:
    return sources_with_fresh_offer(offers, products or {P1}, used_allowed, failing, NOW, registered)


def test_no_offers_cover_nothing() -> None:
    assert covering([]) == ()


def test_sources_come_in_registration_order_not_offer_order() -> None:
    offers = [an_offer("Mercado Livre"), an_offer("Pichau"), an_offer("Kabum")]

    assert covering(offers) == ("Kabum", "Pichau", "Mercado Livre")


def test_an_offer_seen_exactly_the_stale_age_ago_counts() -> None:
    assert covering([an_offer("Kabum", seen_at=NOW - STALE_AFTER)]) == ("Kabum",)


def test_an_offer_older_than_the_stale_age_does_not_count() -> None:
    assert covering([an_offer("Kabum", seen_at=NOW - STALE_AFTER - timedelta(microseconds=1))]) == ()


def test_the_stale_age_is_24_hours() -> None:
    assert timedelta(hours=24) == STALE_AFTER


def test_a_failing_source_does_not_count_however_recent() -> None:
    offers = [an_offer("Kabum"), an_offer("Pichau")]

    assert covering(offers, failing=frozenset({"Kabum"})) == ("Pichau",)


def test_offers_of_other_products_do_not_count() -> None:
    assert covering([an_offer("Kabum", OTHER)]) == ()


def test_any_product_of_the_line_covers_it() -> None:
    offers = [an_offer("Kabum", P1), an_offer("Pichau", P2), an_offer("Terabyte", OTHER)]

    assert covering(offers, {P1, P2}) == ("Kabum", "Pichau")


def test_a_source_that_is_not_registered_gives_no_coverage() -> None:
    assert covering([an_offer("Amazon"), an_offer("Kabum")]) == ("Kabum",)


def test_a_source_given_twice_in_the_registry_is_reported_once_per_registration_entry() -> None:
    assert covering([an_offer("Kabum")], registered=("Kabum",)) == ("Kabum",)


@pytest.mark.parametrize("condition", [Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN])
def test_a_not_new_offer_counts_only_when_used_is_allowed(condition: Condition) -> None:
    offers = [an_offer("Kabum", condition=condition)]

    assert covering(offers, used_allowed=False) == ()
    assert covering(offers, used_allowed=True) == ("Kabum",)


def test_a_new_offer_counts_whether_or_not_used_is_allowed() -> None:
    offers = [an_offer("Kabum")]

    assert covering(offers, used_allowed=False) == ("Kabum",)
    assert covering(offers, used_allowed=True) == ("Kabum",)


def test_stock_is_not_looked_at() -> None:
    assert covering([an_offer("Kabum", stock=0)]) == ("Kabum",)


def test_several_sellers_of_one_source_count_the_source_once() -> None:
    offers = [an_offer("Mercado Livre", seller="Loja A"), an_offer("Mercado Livre", seller="Loja B")]

    assert covering(offers) == ("Mercado Livre",)


def test_a_stale_offer_does_not_hide_a_fresh_one_of_the_same_source() -> None:
    offers = [an_offer("Kabum", seen_at=NOW - timedelta(days=3), offer_id="old"), an_offer("Kabum")]

    assert covering(offers) == ("Kabum",)


def test_no_registered_sources_cover_nothing() -> None:
    assert covering([an_offer("Kabum")], registered=()) == ()


def test_no_products_cover_nothing() -> None:
    assert sources_with_fresh_offer([an_offer("Kabum")], set(), False, NO_FAILING, NOW, REGISTERED) == ()
