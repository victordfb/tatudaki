from datetime import UTC, datetime, timedelta

import pytest

from cava.core.collection.domain.listing_details import ListingKey
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.domain.shipping_quote_validity import QUOTE_VALIDITY, BasketKey, StoredShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

KABUM = SourceId("kabum")
CEP = Cep("70000001")
QUOTED_AT = datetime(2026, 12, 20, 9, 0, tzinfo=BUSINESS_TIME_ZONE)


def item(external_id: str, quantity: int = 1, seller: str = "kabum", url: str | None = None) -> BasketItem:
    return BasketItem(ListingKey(KABUM, seller, external_id), quantity, url or f"https://kabum.example/{external_id}")


def stored(
    fee: str = "39.90", days: int | None = 4, at: datetime = QUOTED_AT, items: tuple[BasketItem, ...] = ()
) -> StoredShippingQuote:
    return StoredShippingQuote(KABUM, CEP, BasketKey.of(items or (item("ryzen", 3),)), Money.of(fee), days, at)


# R2: BasketItem


@pytest.mark.parametrize(
    "url", ["", "  ", "ftp://kabum.example/1", "/produto/1", "kabum.example/1", "https://", "http:// a"]
)
def test_a_basket_item_refuses_a_blank_or_non_http_address(url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        BasketItem(ListingKey(KABUM, "kabum", "1"), 1, url)


@pytest.mark.parametrize("quantity", [0, -1])
def test_a_basket_item_refuses_a_quantity_below_one(quantity: int) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        BasketItem(ListingKey(KABUM, "kabum", "1"), quantity, "https://kabum.example/1")


@pytest.mark.parametrize("url", ["http://kabum.example/1", "HTTPS://kabum.example/1"])
def test_a_basket_item_accepts_http_and_https(url: str) -> None:
    assert BasketItem(ListingKey(KABUM, "kabum", "1"), 1, url).url == url


# R5: basket identity


def test_the_same_items_in_another_order_are_the_same_basket() -> None:
    first = BasketKey.of((item("a", 1), item("b", 2)))
    second = BasketKey.of((item("b", 2), item("a", 1)))

    assert first == second
    assert first.text == second.text


def test_the_lines_are_sorted_seller_then_listing_then_quantity() -> None:
    key = BasketKey.of((item("b", 2, seller="z"), item("c", 1, seller="a"), item("a", 5, seller="z")))

    assert key.lines == (("a", "c", 1), ("z", "a", 5), ("z", "b", 2))


def test_another_quantity_another_item_or_another_seller_is_another_basket() -> None:
    base = BasketKey.of((item("ryzen", 3),))

    assert BasketKey.of((item("ryzen", 2),)) != base
    assert BasketKey.of((item("ryzen", 3), item("ssd", 1))) != base
    assert BasketKey.of((item("ryzen", 3, seller="loja-b"),)) != base


def test_the_same_listing_twice_is_one_line_with_the_sum_of_the_quantities() -> None:
    assert BasketKey.of((item("a", 1), item("a", 2))) == BasketKey.of((item("a", 3),))


def test_the_address_and_prices_are_not_part_of_the_identity() -> None:
    assert BasketKey.of((item("a", 1, url="https://kabum.example/x"),)) == BasketKey.of(
        (item("a", 1, url="https://kabum.example/y"),)
    )


def test_a_basket_key_round_trips_through_its_text() -> None:
    key = BasketKey.of(
        (
            item("ryzen", 3),
            item('ssd, "1TB"', 1, url="https://kabum.example/ssd"),
            item("ção", 2, url="https://kabum.example/c"),
        )
    )

    assert BasketKey.from_text(key.text) == key


def test_an_empty_basket_has_no_key() -> None:
    with pytest.raises(ValueError, match="at least one line"):
        BasketKey.of(())


def test_a_key_made_by_hand_must_be_sorted_with_one_line_per_listing() -> None:
    with pytest.raises(ValueError, match="sorted"):
        BasketKey((("s", "b", 1), ("s", "a", 1)))
    with pytest.raises(ValueError, match="sorted"):
        BasketKey((("s", "a", 1), ("s", "a", 2)))


# R5: validity


def test_the_validity_is_24_hours() -> None:
    assert timedelta(hours=24) == QUOTE_VALIDITY


def test_a_quote_exactly_24_hours_old_is_valid() -> None:
    assert stored().is_valid_at(QUOTED_AT + timedelta(hours=24))


def test_a_quote_24_hours_and_a_second_old_is_not_valid() -> None:
    assert not stored().is_valid_at(QUOTED_AT + timedelta(hours=24, seconds=1))


def test_a_fresh_quote_is_valid() -> None:
    assert stored().is_valid_at(QUOTED_AT)


def test_a_quote_dated_in_the_future_is_still_valid() -> None:
    assert stored().is_valid_at(QUOTED_AT - timedelta(hours=5))


def test_instants_in_other_zones_are_compared_as_instants() -> None:
    quote = stored(at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC))

    assert quote.is_valid_at(datetime(2026, 12, 21, 12, 0, tzinfo=UTC))
    assert not quote.is_valid_at(datetime(2026, 12, 21, 12, 0, 1, tzinfo=UTC))


def test_quoted_at_is_kept_in_the_business_time_zone() -> None:
    quote = stored(at=datetime(2026, 12, 20, 12, 0, tzinfo=UTC))

    assert quote.quoted_at.utcoffset() == quote.quoted_at.astimezone(BUSINESS_TIME_ZONE).utcoffset()
    assert quote.quoted_at == datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def test_the_quote_inside_is_the_fee_and_days() -> None:
    quote = stored("59.90", None).quote

    assert (quote.fee, quote.delivery_business_days) == (Money.of("59.90"), None)


@pytest.mark.parametrize(("fee", "days"), [("-0.01", 3), ("10.00", -1)])
def test_a_negative_fee_or_estimate_is_refused(fee: str, days: int) -> None:
    with pytest.raises(ValueError, match="negative"):
        stored(fee, days)


def test_a_free_quote_without_days_is_accepted() -> None:
    assert stored("0.00", None).quote.fee == Money.zero()
