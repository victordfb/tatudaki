"""R8 / A8.1: the cheapest fresh new offer per product."""

from datetime import datetime, timedelta

import pytest

from cava.core.planning.application.handlers.list_best_offers_handler import ListBestOffersHandler
from cava.core.planning.application.queries.list_best_offers import BestOfferView, ListBestOffers
from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.in_memory import InMemoryOfferCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 28, 11, 0, tzinfo=BUSINESS_TIME_ZONE)
RTX, RYZEN = "rtx-5070", "ryzen-5-7600"


def an_offer(
    offer_id: str,
    product: str = RTX,
    source: str = "Kabum",
    card: str | None = "3500.00",
    pix: str | None = None,
    *,
    condition: Condition = Condition.NEW,
    stock: int | None = None,
    seen_at: datetime = NOW,
    seller: str | None = None,
) -> Offer:
    prices = {}
    if card is not None:
        prices[PaymentMethod.CARD] = Money.of(card)
    if pix is not None:
        prices[PaymentMethod.PIX] = Money.of(pix)
    return Offer(
        OfferId(offer_id),
        ProductId(product),
        OrderGroup(source, seller),
        condition,
        prices,  # type: ignore[arg-type]
        stock,
        None,
        seen_at,
        None,
    )


def best(*offers: Offer, failing: tuple[str, ...] = (), products: tuple[str, ...] = (RTX,), at: datetime = NOW):  # type: ignore[no-untyped-def]
    catalog = InMemoryOfferCatalog(offers, (), (), failing)
    result = ListBestOffersHandler(catalog).handle(ListBestOffers(frozenset(products), at))
    assert isinstance(result, Ok), result
    return result.value


def test_the_cheapest_offer_of_a_product_wins() -> None:
    [view] = best(an_offer("a", card="3600.00"), an_offer("b", source="Pichau", card="3500.00"))

    assert view == BestOfferView(RTX, Money.of("3500.00"), "card", "Pichau", None, NOW)


def test_the_price_is_the_lower_of_the_card_and_the_pix_price() -> None:
    [view] = best(an_offer("a", card="3600.00", pix="3400.00"))

    assert (view.price, view.payment_method) == (Money.of("3400.00"), "pix")


def test_a_pix_only_offer_is_priced_by_its_pix_price() -> None:
    [view] = best(an_offer("a", card=None, pix="3300.00"))

    assert (view.price, view.payment_method) == (Money.of("3300.00"), "pix")


def test_when_card_and_pix_are_equal_pix_is_reported() -> None:
    [view] = best(an_offer("a", card="100.00", pix="100.00"))

    assert view.payment_method == "pix"


@pytest.mark.parametrize("condition", [Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN])
def test_an_offer_that_is_not_new_is_ignored(condition: Condition) -> None:
    assert best(an_offer("a", condition=condition)) == ()


def test_an_out_of_stock_offer_is_ignored_but_unknown_and_positive_stock_count() -> None:
    assert best(an_offer("a", stock=0)) == ()
    assert len(best(an_offer("a", stock=None))) == 1
    assert len(best(an_offer("a", stock=2))) == 1


def test_an_offer_older_than_twenty_four_hours_is_ignored_and_exactly_twenty_four_counts() -> None:
    exactly = NOW - timedelta(hours=24)
    older = exactly - timedelta(microseconds=1)

    assert best(an_offer("a", seen_at=older)) == ()
    assert len(best(an_offer("a", seen_at=exactly))) == 1


def test_a_stale_cheaper_offer_does_not_hide_a_fresh_dearer_one() -> None:
    [view] = best(
        an_offer("stale", card="1.00", seen_at=NOW - timedelta(days=2)), an_offer("fresh", source="Pichau", card="9.00")
    )

    assert view.price == Money.of("9.00")


def test_an_offer_of_a_failing_source_is_ignored() -> None:
    [view] = best(
        an_offer("a", source="Kabum", card="1.00"), an_offer("b", source="Pichau", card="2.00"), failing=("Kabum",)
    )

    assert (view.source, view.price) == ("Pichau", Money.of("2.00"))
    assert best(an_offer("a", source="Kabum"), failing=("Kabum",)) == ()


def test_the_view_carries_the_seller_of_a_marketplace_offer_and_the_seen_instant_in_business_time() -> None:
    [view] = best(an_offer("a", source="Mercado Livre", seller="Loja X"))

    assert (view.source, view.seller) == ("Mercado Livre", "Loja X")
    assert view.seen_at.tzinfo is BUSINESS_TIME_ZONE


def test_a_tie_is_broken_by_the_group_then_the_offer_id_so_the_answer_is_stable() -> None:
    first = best(an_offer("b", source="Pichau"), an_offer("a", source="Kabum"))
    second = best(an_offer("a", source="Kabum"), an_offer("b", source="Pichau"))

    assert first == second
    assert first[0].source == "Kabum"


def test_each_product_gets_its_own_best_ordered_by_product_id_and_products_without_offer_are_absent() -> None:
    views = best(
        an_offer("a", RTX, card="3500.00"),
        an_offer("b", RYZEN, card="900.00"),
        an_offer("c", "other", card="1.00"),
        products=(RYZEN, RTX, "nothing-sold"),
    )

    assert [(view.product_id, view.price) for view in views] == [
        (RTX, Money.of("3500.00")),
        (RYZEN, Money.of("900.00")),
    ]


def test_no_products_asks_nothing_and_answers_nothing() -> None:
    catalog = InMemoryOfferCatalog([an_offer("a")], ())

    assert ListBestOffersHandler(catalog).handle(ListBestOffers(frozenset(), NOW)) == Ok(())


def test_the_age_is_measured_at_the_asked_instant_not_the_real_clock() -> None:
    offer = an_offer("a", seen_at=NOW)

    assert best(offer, at=NOW + timedelta(hours=23)) != ()
    assert best(offer, at=NOW + timedelta(hours=25)) == ()
