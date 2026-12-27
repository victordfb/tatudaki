import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from cava.core.collection.domain.collection_run import CollectionRunId
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import ListingId
from cava.core.collection.domain.listing_details import Condition, ListingKey, Seller
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.price_snapshot import PriceSnapshot
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import Source, SourceId
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

KABUM = SourceId("kabum")
KEY = ListingKey(KABUM, "kabum", "r5-7600")
SEEN_AT = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)
PRICE = Money.of("1099.90")


def observe(
    card: Money | None = PRICE,
    pix: Money | None = None,
    stock: int | None = None,
    *,
    seen_at: datetime = SEEN_AT,
    limit: int | None = None,
    url: str = "https://kabum.example/r5-7600",
    title: str = "Ryzen 5 7600",
    external_id: str = "r5-7600",
) -> ObservedListing:
    seller = Seller("kabum", "Kabum")
    return ObservedListing(
        KABUM, external_id, seller, url, title, Condition.NEW, card, pix, stock, seen_at, per_customer_limit=limit
    )


def snapshot(card: Money | None, pix: Money | None, stock: int | None, seen_at: datetime = SEEN_AT) -> PriceSnapshot:
    return PriceSnapshot(ListingId.new(), CollectionRunId.new(), card, pix, stock, seen_at)


@pytest.mark.parametrize("slug", ["kabum", "mercado-livre", "loja-2"])
def test_a_source_id_is_a_lower_case_slug(slug: str) -> None:
    assert SourceId(slug).value == slug


@pytest.mark.parametrize(
    "text", ["", "Kabum", "mercado livre", "../kabum", "a/b", "-kabum", "kabum-", "a--b", "kabum\n"]
)
def test_text_that_cannot_name_a_folder_safely_is_no_source_id(text: str) -> None:
    with pytest.raises(ValueError, match="slug"):
        SourceId(text)


@pytest.mark.parametrize(
    "build",
    [
        lambda: Source(KABUM, " "),
        lambda: Seller(" ", "Kabum"),
        lambda: Seller("kabum", ""),
        lambda: ListingKey(KABUM, "", "r5-7600"),
        lambda: ListingKey(KABUM, "kabum", " "),
        lambda: ProductQuery(" \t"),
        lambda: Cep("0131010"),
        lambda: Cep("01310-100"),
        lambda: Cep("٠١٢٣٤٥٦٧"),
        lambda: BasketItem(KEY, 0),
        lambda: ShippingQuote(Money.of("-0.01"), 3),
        lambda: ShippingQuote(Money.of("10.00"), -1),
        lambda: observe(external_id=" "),
        lambda: observe(title=" "),
        lambda: observe(url="ftp://kabum.example/r5"),
        lambda: observe(url="/r5-7600"),
        lambda: observe(limit=-1),
    ],
)
def test_invalid_values_are_rejected(build: Callable[[], object]) -> None:
    with pytest.raises(ValueError, match=r"\S"):
        build()


def test_the_smallest_valid_values_are_accepted() -> None:
    assert Cep("01310100").digits == "01310100"
    assert BasketItem(KEY, 1).quantity == 1
    assert ShippingQuote(Money.zero(), None).delivery_business_days is None
    assert ShippingQuote(Money.zero(), 0).delivery_business_days == 0
    assert observe(limit=0).per_customer_limit == 0


@pytest.mark.parametrize("build", [observe, snapshot])
@pytest.mark.parametrize(
    ("card", "pix", "stock"),
    [
        (Money.zero(), None, None),
        (None, Money.zero(), 1),
        (PRICE, Money.of("-1.00"), 1),
        (Money.zero(), None, 0),
        (PRICE, None, -1),
        (None, None, None),
        (None, None, 1),
    ],
)
def test_impossible_prices_and_stock_are_rejected(
    build: Callable[[Money | None, Money | None, int | None], object],
    card: Money | None,
    pix: Money | None,
    stock: int | None,
) -> None:
    with pytest.raises(ValueError, match=r"price|stock"):
        build(card, pix, stock)


@pytest.mark.parametrize("build", [observe, snapshot])
@pytest.mark.parametrize(
    ("card", "pix", "stock"), [(PRICE, None, None), (None, PRICE, 5), (PRICE, PRICE, 0), (None, None, 0)]
)
def test_one_price_is_enough_and_an_out_of_stock_page_needs_none(
    build: Callable[[Money | None, Money | None, int | None], object],
    card: Money | None,
    pix: Money | None,
    stock: int | None,
) -> None:
    build(card, pix, stock)


def test_a_naive_seen_at_is_rejected() -> None:
    naive = datetime(2026, 12, 27, 8, 0)
    with pytest.raises(ValueError, match="naive"):
        observe(seen_at=naive)
    with pytest.raises(ValueError, match="naive"):
        snapshot(PRICE, None, None, naive)


def test_a_snapshot_copies_the_observation_in_sao_paulo_time_and_is_not_suspect() -> None:
    listing_id, run_id = ListingId.new(), CollectionRunId.new()

    taken = PriceSnapshot.of(observe(PRICE, Money.of("989.91"), 7), listing_id, run_id)

    assert (taken.listing_id, taken.run_id, taken.stock, taken.suspect) == (listing_id, run_id, 7, False)
    assert (taken.card_price, taken.pix_price) == (PRICE, Money.of("989.91"))
    assert taken.seen_at.tzinfo is BUSINESS_TIME_ZONE
    assert taken.seen_at.hour == 8


def test_a_snapshot_cannot_be_changed_in_memory() -> None:
    taken = snapshot(PRICE, None, None)

    with pytest.raises(dataclasses.FrozenInstanceError):
        taken.card_price = Money.of("1.00")  # type: ignore[misc]


def test_a_seller_holds_only_its_public_id_name_and_reputation() -> None:
    # BR-COL-13: adding a field here is a privacy decision, so it must break this test. The source is in ListingKey.
    assert [field.name for field in dataclasses.fields(Seller)] == ["external_id", "public_name", "reputation"]


def test_a_failure_detail_is_one_line_of_at_most_500_characters() -> None:
    failure = ConnectorFailure(FailureKind.UNEXPECTED, "first\n  second\r\n" + "x" * 600)

    assert failure.detail.startswith("first second x")
    assert len(failure.detail) == 500
