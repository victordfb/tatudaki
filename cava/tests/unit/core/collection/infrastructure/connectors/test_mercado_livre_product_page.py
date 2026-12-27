from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_product_page import (
    CatalogProduct,
    parse_catalog_page,
    parse_item_page,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import changed, mercado_livre_page
from tests.mercado_livre_pages import (
    ITEM_URL,
    ITEM_USED,
    PRODUCT,
    PRODUCT_URL,
    SITE,
    item_page,
    offer,
    showing,
    structured_of,
    with_state,
    with_structured,
)

LOADED_AT = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
ITEM_NUMBER = 4300000001
UNIVERSAL_CODE_ROW = "<tr><th>Código universal de produto</th><td>0730143314442</td></tr>"
NOWHERE_GOOD = [SITE, f"{SITE}/gz/account-verification?go=x", "https://www.example.com/", f"{SITE}/p/MLB21621/s"]


def loaded(html: str, url: str, final_url: str | None = None, status: int = 200) -> LoadedPage:
    return LoadedPage(url, final_url or url, status, html, LOADED_AT)


def catalog(html: str) -> CatalogProduct:
    result = parse_catalog_page(loaded(html, PRODUCT_URL))
    assert isinstance(result, Ok), result
    assert isinstance(result.value, CatalogProduct)
    return result.value


def item(html: str) -> ObservedListing:
    result = parse_item_page(loaded(html, ITEM_URL))
    assert isinstance(result, Ok), result
    assert isinstance(result.value, ObservedListing)
    return result.value


def assert_unreadable[T](result: Result[T, ConnectorFailure], url: str, about: str = "") -> None:
    assert isinstance(result, Err), result
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{url}: ")
    assert about in result.error.detail
    assert "MARKER" not in result.error.detail


# Catalog page


def test_the_saved_catalog_page_gives_title_and_codes() -> None:
    assert catalog(PRODUCT) == CatalogProduct(
        "Processador AMD Ryzen 5 7600 6 Núcleos 12 Threads AM5",
        ListingIdentifiers(gtin="0730143314442", brand="AMD", model="Ryzen 5 7600", mpn="100-100001015BOX"),
    )


@pytest.mark.parametrize("number", ["MLB21621", "MLB-21621", "mlb21621"])
def test_a_store_number_is_not_an_mpn(number: str) -> None:
    html = with_structured(PRODUCT, structured_of(PRODUCT) | {"mpn": number})

    assert catalog(html).identifiers.mpn is None
    assert catalog(showing(html, f"MPN: {number}")).identifiers.mpn is None
    assert catalog(showing(html, "MPN: 100-1")).identifiers.mpn == "100-1"


def test_the_order_of_the_sources_of_the_gtin() -> None:
    declared = with_structured(PRODUCT, structured_of(PRODUCT) | {"gtin13": "1111111111111"})

    assert catalog(declared).identifiers.gtin == "1111111111111"
    assert catalog(showing(PRODUCT, "EAN: 2222222222222")).identifiers.gtin == "2222222222222"
    in_one_block = changed(PRODUCT, UNIVERSAL_CODE_ROW, "<tr><td>Código universal de produto: 07301433</td></tr>")
    assert catalog(in_one_block).identifiers.gtin == "07301433"
    # The EAN of the recommended product must not fill the gap.
    assert catalog(changed(PRODUCT, UNIVERSAL_CODE_ROW, "")).identifiers.gtin is None


def test_the_codes_of_a_linked_item_are_not_the_products() -> None:
    linked = f'<a href="{ITEM_URL}">EAN: 7890000000017</a>'

    assert catalog(showing(changed(PRODUCT, UNIVERSAL_CODE_ROW, ""), linked)).identifiers.gtin is None


@pytest.mark.parametrize("name", [None, "", " ", 5, [], "Ryzen\ud83d"])
def test_a_catalog_page_needs_a_name(name: object) -> None:
    html = with_structured(PRODUCT, structured_of(PRODUCT) | {"name": name})

    assert_unreadable(parse_catalog_page(loaded(html, PRODUCT_URL)), PRODUCT_URL, "name")


@pytest.mark.parametrize("html", ["", "<h1>MARKER</h1>", mercado_livre_page("verification")])
def test_a_catalog_page_without_the_product_is_unreadable(html: str) -> None:
    assert_unreadable(parse_catalog_page(loaded(html, PRODUCT_URL)), PRODUCT_URL, "JSON-LD")


@pytest.mark.parametrize("final_url", [*NOWHERE_GOOD, f"{SITE}/x/p/MLB99999", ITEM_URL])
@pytest.mark.parametrize("status", [200, 404])
def test_a_catalog_page_led_elsewhere_is_unreadable(final_url: str, status: int) -> None:
    assert_unreadable(parse_catalog_page(loaded(PRODUCT, PRODUCT_URL, final_url, status)), PRODUCT_URL)


def test_a_catalog_page_may_get_a_new_name() -> None:
    result = parse_catalog_page(loaded(PRODUCT, PRODUCT_URL, f"{SITE}/novo-nome/p/MLB21621"))

    assert isinstance(result, Ok)


# Single-item page


def test_the_saved_item_page() -> None:
    # The whole listing is compared: the related product's PIX price and limit, and the JSON-LD number, are not used.
    assert item(ITEM_USED) == ObservedListing(
        source_id=SourceId("mercado-livre"),
        external_id="MLB4300000001",
        seller=Seller("4001", "Vendedor de Usados", "5_green"),
        url=ITEM_URL,
        title="Processador AMD Ryzen 5 5600 AM4",
        condition=Condition.USED,
        card_price=Money.of("650.00"),
        pix_price=None,
        stock=1,
        seen_at=LOADED_AT,
        per_customer_limit=None,
        identifiers=ListingIdentifiers(brand="AMD", model="Ryzen 5 5600"),
    )


def test_the_address_of_an_item_is_stored_clean() -> None:
    result = parse_item_page(loaded(ITEM_USED, ITEM_URL, f"{ITEM_URL}?searchVariation=1#x"))

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert result.value.url == ITEM_URL


def test_the_limit_of_an_item_is_read() -> None:
    assert item(showing(ITEM_USED, "Limite de 2 unidades por CPF")).per_customer_limit == 2


def test_the_text_of_a_linked_catalog_product_is_not_the_items() -> None:
    linked = f'<a href="{PRODUCT_URL}">R$ 650,00 no Pix<br>Limite de 2 unidades por CPF</a>'

    assert item(showing(ITEM_USED, linked)) == item(ITEM_USED)


def test_a_mark_in_the_title_wins_on_an_item() -> None:
    html = item_page(offer(ITEM_NUMBER, status="active"))
    marked = with_structured(html, structured_of(html) | {"name": "Ryzen 5 5600 open box"})

    assert (item(html).condition, item(marked).condition) == (Condition.NEW, Condition.USED)


def test_an_item_whose_pix_price_is_only_in_the_text_is_unreadable() -> None:
    html = showing(ITEM_USED, "R$ 650,00 no Pix")

    assert_unreadable(parse_item_page(loaded(html, ITEM_URL)), ITEM_URL, "no Pix")


def test_a_paused_item_is_out_of_stock_and_a_closed_one_is_gone() -> None:
    assert item(item_page(offer(ITEM_NUMBER, status="paused"))).stock == 0
    closed_url = ITEM_URL.replace("4300000001", "4300000002")
    assert parse_item_page(loaded(mercado_livre_page("item_closed"), closed_url)) == Ok(ListingGone())


@pytest.mark.parametrize("status", [None, "under_review", "", 1])
def test_an_item_needs_a_known_status(status: object) -> None:
    result = parse_item_page(loaded(item_page(offer(ITEM_NUMBER, status=status)), ITEM_URL))

    assert_unreadable(result, ITEM_URL, "status")


@pytest.mark.parametrize("data", [None, [], "x", offer(5, status="active"), {"status": "closed"}])
def test_an_item_page_must_show_the_item_of_its_address(data: object) -> None:
    assert_unreadable(parse_item_page(loaded(item_page(data), ITEM_URL)), ITEM_URL)


def test_an_item_page_needs_its_data_and_its_name() -> None:
    assert_unreadable(parse_item_page(loaded(with_state(ITEM_USED, None), ITEM_URL)), ITEM_URL, "initialState.offer")
    assert_unreadable(parse_item_page(loaded(with_structured(ITEM_USED, {}), ITEM_URL)), ITEM_URL, "JSON-LD")
    assert_unreadable(parse_item_page(loaded(mercado_livre_page("verification"), ITEM_URL)), ITEM_URL)


@pytest.mark.parametrize("final_url", [*NOWHERE_GOOD, PRODUCT_URL, ITEM_URL.replace("4300000001", "7")])
@pytest.mark.parametrize("status", [200, 404])
def test_an_item_page_led_elsewhere_is_unreadable(final_url: str, status: int) -> None:
    assert_unreadable(parse_item_page(loaded(ITEM_USED, ITEM_URL, final_url, status)), ITEM_URL)


@pytest.mark.parametrize("status", [404, 410])
def test_a_page_that_does_not_exist_is_gone(status: int) -> None:
    assert parse_item_page(loaded("", ITEM_URL, status=status)) == Ok(ListingGone())
    assert parse_catalog_page(loaded("", PRODUCT_URL, status=status)) == Ok(ListingGone())
