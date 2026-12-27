from datetime import datetime

import pytest

from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.connectors.mercado_livre.top_sellers import top_sellers
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

NEW, USED, REFURBISHED, UNKNOWN = Condition.NEW, Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN


def listing(
    name: str,
    card: str | None,
    condition: Condition = NEW,
    *,
    pix: str | None = None,
    seller: str | None = None,
    stock: int | None = 5,
) -> ObservedListing:
    return ObservedListing(
        source_id=SourceId("mercado-livre"),
        external_id=name,
        seller=Seller(seller or name, "Loja"),
        url="https://www.mercadolivre.com.br/p/MLB1",
        title="Ryzen",
        condition=condition,
        card_price=None if card is None else Money.of(card),
        pix_price=None if pix is None else Money.of(pix),
        stock=stock,
        seen_at=datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE),
    )


def ranked(*offers: ObservedListing) -> str:
    return "".join(offer.external_id for offer in top_sellers(offers))


def test_the_five_cheapest_new_offers_are_kept_in_order() -> None:
    prices = ["109", "101", "107", "103", "105", "108", "102", "106", "104"]
    offers = [listing(name, price) for name, price in zip("abcdefghi", prices, strict=True)]

    assert ranked(*offers) == "bgdie"
    assert ranked(*offers, listing("z", "1", USED)) == "bgdie"


def test_the_other_conditions_compete_together_after_the_new_ones() -> None:
    offers = [
        listing("u", "50", UNKNOWN),
        listing("n", "300"),
        listing("s", "70", USED),
        listing("v", "80", UNKNOWN),
        listing("m", "200"),
        listing("t", "60", USED),
        listing("o", "250"),
    ]

    assert ranked(*offers) == "monut"
    assert ranked(listing("a", "3", USED), listing("b", "2", REFURBISHED), listing("c", "1", UNKNOWN)) == "cba"


def test_the_lower_of_card_and_pix_counts() -> None:
    offers = [listing("a", "100"), listing("b", "110", pix="90"), listing("c", None, pix="95"), listing("d", "92")]

    assert ranked(*offers) == "bdca"


def test_equal_prices_keep_page_order() -> None:
    offers = [listing(name, "100") for name in "gacebfd"]

    assert ranked(*offers) == "gaceb"
    assert ranked(listing("z", "100"), listing("a", "120", pix="100")) == "za"


def test_a_seller_counts_once_with_its_best_offer() -> None:
    offers = [
        listing("a", "100", seller="S"),
        listing("b", "90", seller="S"),
        listing("c", "10", USED, seller="S"),
        *(listing(name, "200") for name in "defgh"),
    ]

    assert ranked(*offers) == "bdefg"


@pytest.mark.parametrize("price", ["1", None])
def test_offers_without_stock_are_left_out(price: str | None) -> None:
    out = listing("a", price, stock=0)

    assert ranked(out, listing("b", "5", stock=None)) == "b"
    assert ranked(out) == ""
    assert ranked(out, listing("c", "9", seller="a")) == "c"
