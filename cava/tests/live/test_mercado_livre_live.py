"""Reads the real Mercado Livre, at Cava's polite pace. It checks the shape of the answers, because values change."""

from collections import defaultdict
from pathlib import Path

import pytest

from cava.app.composition_root import build_source_connectors
from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition
from cava.core.collection.domain.observation import ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import MERCADO_LIVRE
from cava.core.shared_kernel.clock import SaoPauloClock
from cava.core.shared_kernel.result import Err, Result

pytestmark = pytest.mark.live

CATALOG_URL = "https://www.mercadolivre.com.br/p/MLB"
ITEM_URL = "https://produto.mercadolivre.com.br/MLB-"


def answer_of[T](result: Result[T, ConnectorFailure], action: str) -> T:
    if isinstance(result, Err):
        pytest.fail(f"{action} failed: {result.error.kind}: {result.error.detail}")
    return result.value


def assert_looks_like_a_mercado_livre_listing(listing: ObservedListing) -> None:
    prices = [price for price in (listing.card_price, listing.pix_price) if price is not None]
    assert prices or listing.stock == 0
    assert all(price.is_positive() for price in prices)
    assert listing.source_id == MERCADO_LIVRE.source_id
    assert listing.external_id.startswith("MLB")
    assert listing.url.startswith((CATALOG_URL, ITEM_URL))
    assert listing.title.strip()
    assert listing.seller.external_id.strip()
    assert listing.seller.public_name.strip()


def test_mercado_livre_is_searched_and_refreshed(tmp_path: Path) -> None:
    # One object for both sessions, so that they share the wait between pages.
    connectors = build_source_connectors(BrowserSettings(tmp_path / "profiles"), SaoPauloClock())

    with connectors.open(MERCADO_LIVRE.source_id) as connector:
        found = answer_of(connector.search(ProductQuery("Ryzen 5 7600")), "the search")
    assert found, "the search found nothing"
    sellers_by_product: dict[str, set[str]] = defaultdict(set)
    for listing in found:
        assert_looks_like_a_mercado_livre_listing(listing)
        if listing.url.startswith(CATALOG_URL):
            sellers_by_product[listing.url.partition("?")[0]].add(listing.seller.external_id)
    assert any(len(sellers) >= 2 for sellers in sellers_by_product.values()), "no product has two or more sellers"
    # A field that has another name on the real page would otherwise pass as an unknown condition.
    assert any(listing.condition is not Condition.UNKNOWN for listing in found), "no listing has a stated condition"

    in_catalog = next(listing for listing in found if listing.url.startswith(CATALOG_URL))
    # A second session, because the first one would answer from its memory of the run's pages.
    with connectors.open(MERCADO_LIVRE.source_id) as connector:
        refreshed = answer_of(connector.refresh(Listing.first_seen(in_catalog)), "the refresh")
    assert isinstance(refreshed, ObservedListing), "an offer just found is gone"
    assert_looks_like_a_mercado_livre_listing(refreshed)
    assert refreshed.external_id == in_catalog.external_id


def test_mercado_livre_shipping_is_quoted_for_a_public_cep(tmp_path: Path) -> None:
    """The calculator was never observed, so a failure here usually means that the assumed layout has to change."""
    connectors = build_source_connectors(BrowserSettings(tmp_path / "profiles"), SaoPauloClock())
    with connectors.open(MERCADO_LIVRE.source_id) as connector:
        found = answer_of(connector.search(ProductQuery("Ryzen 5 7600")), "the search")
    assert found, "the search found nothing"
    listing = Listing.first_seen(found[0])
    basket = (BasketItem(listing.key, 1, listing.url),)

    with connectors.open(MERCADO_LIVRE.source_id) as connector:
        quote = answer_of(connector.shipping_quote(basket, Cep("01310100")), "the shipping quote")

    assert quote is None or isinstance(quote, ShippingQuote), "Mercado Livre answered with something else than a quote"
    if quote is not None:
        assert not quote.fee.is_negative()
        assert quote.delivery_business_days is None or quote.delivery_business_days >= 0
