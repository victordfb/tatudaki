import copy
import logging
from collections.abc import Callable, Iterator
from datetime import timedelta
from typing import Any

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing import Listing
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.product_query import ProductQuery
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.infrastructure.browser.calculator_script import OpenPage
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import (
    MERCADO_LIVRE,
    MercadoLivreConnector,
)
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import SavedPages, mercado_livre_page
from tests.mercado_livre_pages import (
    ITEM_URL,
    ITEM_USED,
    PRODUCT,
    PRODUCT_URL,
    SELLERS_TWO,
    SELLERS_URL,
    SITE,
    Json,
    item_page,
    offer,
    sellers_page,
    showing,
    state_of,
    structured_of,
    with_state,
    with_structured,
)

QUERY = ProductQuery("Ryzen 5 7600")
SEARCH_URL = "https://lista.mercadolivre.com.br/ryzen-5-7600"
TIMEOUT = ConnectorFailure(FailureKind.TIMEOUT, "slow page")
CODES = ListingIdentifiers(gtin="0730143314442", brand="AMD", model="Ryzen 5 7600", mpn="100-100001015BOX")
VERIFICATION = mercado_livre_page("verification")
MISSING = object()


@pytest.fixture
def pages() -> SavedPages:
    """A search that finds the catalog product alone, sold by "ABC" and "XYZ"."""
    pages = SavedPages()
    finds(pages, PRODUCT_URL)
    pages.serve(PRODUCT_URL, PRODUCT)
    pages.serve(SELLERS_URL, SELLERS_TWO)
    pages.serve(ITEM_URL, ITEM_USED)
    return pages


def finds(pages: SavedPages, *urls: str) -> None:
    pages.serve(SEARCH_URL, "<main>" + "".join(f'<a href="{url}">x</a>' for url in urls) + "</main>")


def product_url(number: int) -> str:
    return f"{SITE}/p/MLB{number}"


def has_products(pages: SavedPages, *numbers: int) -> None:
    """Catalog products `MLB<number>`, each with one offer of the item with that number followed by a zero."""
    finds(pages, *(product_url(number) for number in numbers))
    for number in numbers:
        pages.serve(product_url(number), PRODUCT)
        pages.serve(f"{product_url(number)}/s", sellers_page(offer(number * 10)))


def search(pages: SavedPages) -> tuple[ObservedListing, ...]:
    result = MercadoLivreConnector(pages).search(QUERY)
    assert isinstance(result, Ok), result
    return result.value


def items(found: tuple[ObservedListing, ...]) -> list[str]:
    return [listing.external_id for listing in found]


def listing(item: int, *, product: int = 21621, url: str | None = None) -> Listing:
    return Listing.first_seen(
        ObservedListing(
            source_id=MERCADO_LIVRE.source_id,
            external_id=f"MLB{item}",
            seller=Seller(str(item), "Nome antigo"),
            url=url or f"{SITE}/p/MLB{product}?pdp_filters=item_id:MLB{item}",
            title="Título guardado",
            condition=Condition.NEW,
            card_price=Money.of("1.00"),
            pix_price=None,
            stock=None,
            seen_at=SavedPages().loaded_at,
            identifiers=CODES,
        )
    )


ITEM_LISTING = listing(4300000001, url=ITEM_URL)


def unreadable[T](result: Result[T, ConnectorFailure]) -> ConnectorFailure:
    assert isinstance(result, Err), result
    assert result.error.kind is FailureKind.UNREADABLE
    return result.error


# R1, R6: search


def test_each_seller_is_a_listing(pages: SavedPages) -> None:
    abc, xyz = search(pages)

    assert abc == ObservedListing(
        source_id=MERCADO_LIVRE.source_id,
        external_id="MLB4000000001",
        seller=Seller("1001", "ABC", "platinum"),
        url=f"{SITE}/p/MLB21621?pdp_filters=item_id:MLB4000000001",
        title="Processador AMD Ryzen 5 7600 6 Núcleos 12 Threads AM5",
        condition=Condition.NEW,
        card_price=Money.of("1020.00"),
        pix_price=None,
        stock=5,
        seen_at=pages.loaded_at,
        per_customer_limit=None,
        identifiers=CODES,
    )
    assert (xyz.seller, xyz.card_price) == (Seller("1002", "XYZ", "gold"), Money.of("1035.00"))
    assert pages.reads == [SEARCH_URL, PRODUCT_URL, SELLERS_URL]


def test_the_first_five_results_are_opened(pages: SavedPages) -> None:
    pages.serve(SEARCH_URL, mercado_livre_page("search_results"))
    third = f"{SITE}/processador-exemplo-3/p/MLB300003"
    fourth = "https://produto.mercadolivre.com.br/MLB-300004-processador-exemplo-4-_JM"
    fifth = f"{SITE}/p/MLB300005"
    pages.serve(third, PRODUCT)
    pages.serve(f"{SITE}/p/MLB300003/s", sellers_page(offer(3)))
    pages.serve(fourth, item_page(offer(300004, status="active")))
    pages.serve(fifth, PRODUCT)
    pages.serve(f"{SITE}/p/MLB300005/s", sellers_page(offer(5)))

    found = search(pages)

    assert items(found) == ["MLB4000000001", "MLB4000000002", "MLB4300000001", "MLB3", "MLB300004", "MLB5"]
    assert pages.reads == [
        SEARCH_URL,
        *(PRODUCT_URL, SELLERS_URL),
        ITEM_URL,
        *(third, f"{SITE}/p/MLB300003/s"),
        fourth,
        *(fifth, f"{SITE}/p/MLB300005/s"),
    ]


def test_no_results_reads_no_product(pages: SavedPages) -> None:
    pages.serve(SEARCH_URL, mercado_livre_page("search_no_results"))

    assert search(pages) == ()
    assert pages.reads == [SEARCH_URL]


def test_a_bad_result_is_skipped_and_logged(pages: SavedPages, caplog: pytest.LogCaptureFixture) -> None:
    has_products(pages, 1, 2, 3)
    pages.serve(f"{product_url(2)}/s", "<p>MARKER</p>")

    assert items(search(pages)) == ["MLB10", "MLB30"]
    assert f"{product_url(2)}/s" in caplog.text
    assert "MARKER" not in caplog.text


def test_three_bad_results_in_a_row_stop_the_search(pages: SavedPages) -> None:
    has_products(pages, 1, 2, 3, 4, 5)
    for number in (2, 3, 4):
        pages.fail(product_url(number), TIMEOUT)

    assert items(search(pages)) == ["MLB10"]
    assert product_url(5) not in pages.reads


def test_only_bad_results_fail_with_the_last_failure(pages: SavedPages) -> None:
    has_products(pages, 1, 2)
    last = ConnectorFailure(FailureKind.UNREACHABLE, "the second")
    pages.fail(product_url(1), TIMEOUT)
    pages.fail(product_url(2), last)

    assert MercadoLivreConnector(pages).search(QUERY) == Err(last)


def test_a_catalog_page_without_a_product_is_a_failure_and_its_sellers_are_not_read(pages: SavedPages) -> None:
    pages.serve(PRODUCT_URL, with_structured(PRODUCT, {}))

    failure = unreadable(MercadoLivreConnector(pages).search(QUERY))

    assert failure.detail.startswith(PRODUCT_URL)
    assert failure.page == PRODUCT_URL
    assert pages.reads == [SEARCH_URL, PRODUCT_URL]


@pytest.mark.parametrize("status", [404, 410])
def test_a_result_that_is_gone_is_no_failure(pages: SavedPages, status: int) -> None:
    pages.serve(PRODUCT_URL, "", status=status)

    assert search(pages) == ()


@pytest.mark.parametrize("url", [SEARCH_URL, PRODUCT_URL, SELLERS_URL])
@pytest.mark.parametrize("kind", [FailureKind.UNREACHABLE, FailureKind.DISALLOWED])
def test_a_failure_of_the_reader_is_passed_on(pages: SavedPages, url: str, kind: FailureKind) -> None:
    pages.fail(url, ConnectorFailure(kind, "why"))

    assert MercadoLivreConnector(pages).search(QUERY) == Err(ConnectorFailure(kind, "why"))


# R3: the sellers list


def test_the_saved_page_with_nine_new_offers_gives_the_five_cheapest(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, mercado_livre_page("sellers_nine_new"))

    prices = [(found.card_price, found.condition) for found in search(pages)]

    assert prices == [(Money.of(price), Condition.NEW) for price in ("1010", "1020", "1030", "1040", "1050")]


def test_a_product_without_available_offers_adds_nothing_and_is_no_failure(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1, quantity=0), offer(2, status="paused"), offer(3, status="closed")))
    assert search(pages) == ()

    pages.serve(SELLERS_URL, sellers_page())
    assert search(pages) == ()


def test_the_cheapest_offer_may_be_on_a_later_page(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(*(offer(n, 1000 + n) for n in range(1, 7)), total=8))
    pages.serve(f"{SELLERS_URL}?page=2", sellers_page(offer(1, 5), offer(7, 900), offer(8, 2000), total=8))

    found = search(pages)

    assert items(found) == ["MLB7", "MLB1", "MLB2", "MLB3", "MLB4"]
    assert found[1].card_price == Money.of("1001.00")  # the first sight of an item wins
    assert pages.reads[-2:] == [SELLERS_URL, f"{SELLERS_URL}?page=2"]


def test_a_sixth_page_is_never_read(pages: SavedPages, caplog: pytest.LogCaptureFixture) -> None:
    for page in range(1, 6):
        url = SELLERS_URL if page == 1 else f"{SELLERS_URL}?page={page}"
        pages.serve(url, sellers_page(offer(page, 1000 - page), total=6))

    connector = MercadoLivreConnector(pages)
    found = connector.search(QUERY)
    connector.refresh(listing(1))

    assert isinstance(found, Ok)
    assert items(found.value) == ["MLB5", "MLB4", "MLB3", "MLB2", "MLB1"]
    assert pages.reads[-1] == f"{SELLERS_URL}?page=5"
    # Once, though the list was used twice.
    assert [record.levelno for record in caplog.records] == [logging.WARNING]


def test_five_full_pages_need_no_warning(pages: SavedPages, caplog: pytest.LogCaptureFixture) -> None:
    for page in range(1, 6):
        url = SELLERS_URL if page == 1 else f"{SELLERS_URL}?page={page}"
        pages.serve(url, sellers_page(offer(page), total=5))

    assert len(search(pages)) == 5
    assert caplog.records == []


def test_a_page_with_nothing_new_ends_the_list(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1), total=9))
    pages.serve(f"{SELLERS_URL}?page=2", sellers_page(offer(1), total=9))
    connector = MercadoLivreConnector(pages)

    found = connector.search(QUERY)

    assert isinstance(found, Ok)
    assert items(found.value) == ["MLB1"]
    assert pages.reads[-1] == f"{SELLERS_URL}?page=2"
    unreadable(connector.refresh(listing(2)))  # the list is incomplete, so its absence proves nothing


def test_a_later_page_cannot_make_the_list_look_complete(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1), total=9))
    pages.serve(f"{SELLERS_URL}?page=2", sellers_page(offer(2), total=1))
    pages.serve(f"{SELLERS_URL}?page=3", sellers_page(total=0))

    unreadable(MercadoLivreConnector(pages).refresh(listing(3)))


@pytest.mark.parametrize("bad", ["damaged", "timeout", "404"])
def test_a_later_page_that_fails_fails_the_product(pages: SavedPages, bad: str) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1), total=2))
    second = f"{SELLERS_URL}?page=2"
    if bad == "timeout":
        pages.fail(second, TIMEOUT)
    else:
        pages.serve(second, "", status=404 if bad == "404" else 200)
    connector = MercadoLivreConnector(pages)

    for result in (connector.search(QUERY), connector.refresh(listing(1)), connector.refresh(listing(2))):
        assert isinstance(result, Err)
        assert result.error.page == second
    assert pages.reads.count(second) == 1


def test_an_unreadable_offer_is_skipped_and_counted_in_the_log(
    pages: SavedPages, caplog: pytest.LogCaptureFixture
) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1), offer(2, condition="MARKER", status="MARKER"), None, offer(4)))

    assert items(search(pages)) == ["MLB1", "MLB4"]
    [record] = caplog.records
    assert "2 unreadable" in record.getMessage()
    assert "MARKER" not in caplog.text


def test_a_product_with_no_readable_offer_fails(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1, status="MARKER"), offer(2, status="MARKER")))

    failure = unreadable(MercadoLivreConnector(pages).search(QUERY))

    assert failure.detail.startswith(SELLERS_URL)
    assert "status" in failure.detail
    assert "MARKER" not in failure.detail


def test_offers_that_the_page_counts_and_does_not_show_are_a_failure(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(total=3))

    unreadable(MercadoLivreConnector(pages).search(QUERY))


class LaterPages(SavedPages):
    """Each page is loaded a minute after the one before."""

    def read(self, url: str, wait_for: str | None = None) -> Result[LoadedPage, ConnectorFailure]:
        self.loaded_at += timedelta(minutes=1)
        return super().read(url, wait_for)


def test_an_offer_is_seen_when_its_sellers_page_was_loaded() -> None:
    pages = LaterPages()
    start = pages.loaded_at
    finds(pages, PRODUCT_URL)
    pages.serve(PRODUCT_URL, PRODUCT)
    pages.serve(SELLERS_URL, sellers_page(offer(1, 10), total=2))
    pages.serve(f"{SELLERS_URL}?page=2", sellers_page(offer(2, 20), total=2))

    assert [found.seen_at - start for found in search(pages)] == [timedelta(minutes=3), timedelta(minutes=4)]


@pytest.mark.parametrize(
    "text",
    [
        "Cupom de R$ 50 OFF",
        "Assinantes pagam R$ 900,00",
        "<s>R$ 1.399,00</s>",
        "12x de R$ 98,03",
        "Limite de 1 por CPF",
    ],
)
def test_other_texts_change_nothing(pages: SavedPages, text: str) -> None:
    expected = search(pages)
    pages.serve(PRODUCT_URL, showing(PRODUCT, text))
    pages.serve(SELLERS_URL, showing(SELLERS_TWO, text))

    assert search(pages) == expected


def test_card_and_pix_prices_are_kept_apart(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1, 1020, pix=969), text="R$ 969,00 no Pix"))
    connector = MercadoLivreConnector(pages)

    found, refreshed = connector.search(QUERY), connector.refresh(listing(1))

    assert isinstance(found, Ok)
    assert isinstance(refreshed, Ok)
    for seen in (found.value[0], refreshed.value):
        assert isinstance(seen, ObservedListing)
        assert (seen.card_price, seen.pix_price) == (Money.of("1020.00"), Money.of("969.00"))


# R7: refresh


def test_the_listings_of_a_product_cost_one_read(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(*(offer(n, 100 * n, quantity=n) for n in range(1, 6))))
    connector = MercadoLivreConnector(pages)

    for number in range(1, 6):
        result = connector.refresh(listing(number))
        assert isinstance(result, Ok)
        found = result.value
        assert isinstance(found, ObservedListing)
        assert (found.external_id, found.card_price, found.stock) == (f"MLB{number}", Money.of(f"{number}00"), number)
        # The sellers page has neither title nor codes, and the seller's public name may change.
        assert (found.title, found.identifiers) == ("Título guardado", CODES)
        assert found.seller.public_name == f"Loja {number}"
        assert (found.url, found.seen_at) == (listing(number).url, pages.loaded_at)
    assert pages.reads == [SELLERS_URL]


def test_a_refresh_after_a_search_reads_nothing_more(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, mercado_livre_page("sellers_nine_new"))
    connector = MercadoLivreConnector(pages)
    connector.search(QUERY)
    reads = list(pages.reads)

    result = connector.refresh(listing(4100000001))  # the dearest one

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert result.value.card_price == Money.of("1090.00")
    assert pages.reads == reads


def test_a_paused_offer_is_out_of_stock_on_refresh(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1, status="paused")))

    result = MercadoLivreConnector(pages).refresh(listing(1))

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert result.value.stock == 0


@pytest.mark.parametrize("html", [sellers_page(offer(2)), sellers_page(), sellers_page(offer(1, status="closed"))])
def test_an_item_out_of_a_complete_list_is_gone(pages: SavedPages, html: str) -> None:
    pages.serve(SELLERS_URL, html)

    assert MercadoLivreConnector(pages).refresh(listing(1)) == Ok(ListingGone())


@pytest.mark.parametrize(
    "html", [sellers_page(offer(2), offer(3, quantity=-1)), sellers_page(offer(2), None), sellers_page(total=1)]
)
def test_an_item_out_of_a_doubtful_list_is_unreadable(pages: SavedPages, html: str) -> None:
    pages.serve(SELLERS_URL, html)
    pages.serve(f"{SELLERS_URL}?page=2", html)

    failure = unreadable(MercadoLivreConnector(pages).refresh(listing(1)))

    assert failure.page == SELLERS_URL


def test_an_unreadable_offer_fails_only_its_own_listing(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1, quantity=-1), offer(2)))
    connector = MercadoLivreConnector(pages)

    assert "available_quantity" in unreadable(connector.refresh(listing(1))).detail
    assert isinstance(connector.refresh(listing(2)), Ok)


@pytest.mark.parametrize("status", [404, 410])
def test_a_page_that_does_not_exist_is_gone(pages: SavedPages, status: int) -> None:
    pages.serve(SELLERS_URL, "", status=status)
    pages.serve(ITEM_URL, "", status=status)
    connector = MercadoLivreConnector(pages)

    assert connector.refresh(listing(1)) == Ok(ListingGone())
    assert connector.refresh(ITEM_LISTING) == Ok(ListingGone())


def test_an_item_page_is_refreshed_from_itself(pages: SavedPages) -> None:
    result = MercadoLivreConnector(pages).refresh(ITEM_LISTING)

    assert isinstance(result, Ok)
    assert isinstance(result.value, ObservedListing)
    assert (result.value.external_id, result.value.card_price) == ("MLB4300000001", Money.of("650.00"))
    assert pages.reads == [ITEM_URL]


def test_a_closed_item_is_gone(pages: SavedPages) -> None:
    pages.serve(ITEM_URL, item_page(offer(4300000001, status="closed")))

    assert MercadoLivreConnector(pages).refresh(ITEM_LISTING) == Ok(ListingGone())


@pytest.mark.parametrize(
    "final_url", [f"{SITE}/p/MLB9/s", ITEM_URL.replace("4300000001", "9"), f"{SITE}/gz/account-verification", SITE]
)
def test_a_refresh_led_elsewhere_is_unreadable(pages: SavedPages, final_url: str) -> None:
    pages.serve(SELLERS_URL, SELLERS_TWO, final_url=final_url)
    pages.serve(ITEM_URL, ITEM_USED, final_url=final_url)
    connector = MercadoLivreConnector(pages)

    assert unreadable(connector.refresh(listing(4000000001))).page == SELLERS_URL
    assert unreadable(connector.refresh(ITEM_LISTING)).page == ITEM_URL


# R8: failures


@pytest.mark.parametrize("html", [VERIFICATION, "", "<p>MARKER</p>"])
def test_a_page_that_failed_is_not_asked_for_again(pages: SavedPages, html: str) -> None:
    for url in (SELLERS_URL, ITEM_URL):
        pages.serve(url, html)
    finds(pages, PRODUCT_URL, ITEM_URL)
    connector = MercadoLivreConnector(pages)

    connector.search(QUERY)
    for number in range(1, 6):
        assert unreadable(connector.refresh(listing(number))).page == SELLERS_URL
    assert "MARKER" not in unreadable(connector.refresh(ITEM_LISTING)).detail

    assert pages.reads == [SEARCH_URL, PRODUCT_URL, SELLERS_URL, ITEM_URL]


DAMAGES: list[object] = [MISSING, None, True, -1, 0, 1.5, 10**30, "", "x", "\ud83d", [], [1], {}, {"a": 1}]


def paths_of(data: object, start: tuple[str | int, ...] = ()) -> Iterator[tuple[str | int, ...]]:
    entries = data.items() if isinstance(data, dict) else enumerate(data) if isinstance(data, list) else ()
    for key, value in entries:
        yield (*start, key)
        yield from paths_of(value, (*start, key))


def damaged_versions(html: str, read: Callable[[str], Json], write: Callable[[str, object], str]) -> Iterator[str]:
    original = read(html)
    for path in paths_of(original):
        for damage in DAMAGES:
            data = copy.deepcopy(original)
            parent: Any = data
            for key in path[:-1]:
                parent = parent[key]
            if damage is MISSING:
                del parent[path[-1]]
            else:
                parent[path[-1]] = damage
            yield write(html, data)


def assert_no_damage_escapes(url: str, html: str) -> None:
    """Neither an exception nor a text that the database could not store."""
    pages = SavedPages()
    finds(pages, PRODUCT_URL, ITEM_URL)
    for good_url, good in ((PRODUCT_URL, PRODUCT), (SELLERS_URL, SELLERS_TWO), (ITEM_URL, ITEM_USED)):
        pages.serve(good_url, good)
    pages.serve(url, html)
    pages.serve(f"{SELLERS_URL}?page=2", html)
    connector = MercadoLivreConnector(pages)
    answers = [connector.search(QUERY), connector.refresh(listing(4000000001)), connector.refresh(ITEM_LISTING)]
    for answer in answers:
        if isinstance(answer, Err):
            assert answer.error.kind is FailureKind.UNREADABLE
        assert "\\ud83d" not in repr(answer)


@pytest.mark.parametrize(
    ("url", "html", "read", "write"),
    [
        (SELLERS_URL, SELLERS_TWO, state_of, with_state),
        (ITEM_URL, ITEM_USED, state_of, with_state),
        (ITEM_URL, ITEM_USED, structured_of, with_structured),
        (PRODUCT_URL, PRODUCT, structured_of, with_structured),
    ],
    ids=["sellers", "item offer", "item JSON-LD", "catalog JSON-LD"],
)
def test_no_damaged_field_makes_the_connector_raise(
    url: str, html: str, read: Callable[[str], Json], write: Callable[[str, object], str]
) -> None:
    for damaged in damaged_versions(html, read, write):
        assert_no_damage_escapes(url, damaged)


@pytest.mark.parametrize(("url", "html"), [(SELLERS_URL, SELLERS_TWO), (ITEM_URL, ITEM_USED), (PRODUCT_URL, PRODUCT)])
def test_no_page_cut_short_makes_the_connector_raise(url: str, html: str) -> None:
    for end in range(0, len(html), 25):
        assert_no_damage_escapes(url, html[:end])


def test_half_an_emoji_in_the_visible_text_is_not_kept() -> None:
    for text in ("Modelo: Ryzen\ud83d", "MPN: 1\ud83d", "R$ 1.020,00\ud83d no Pix", "\ud83d"):
        assert_no_damage_escapes(PRODUCT_URL, showing(PRODUCT.replace("<tr><th>Modelo", "<tr><th>Outro"), text))
        assert_no_damage_escapes(SELLERS_URL, showing(SELLERS_TWO, text))
        assert_no_damage_escapes(ITEM_URL, showing(ITEM_USED.replace("<tr><th>Modelo", "<tr><th>Outro"), text))


HUMAN_CHECK = ConnectorFailure(FailureKind.HUMAN_CHECK, "asked for a human check")


@pytest.mark.parametrize("checked_url", [product_url(2), f"{product_url(2)}/s"], ids=["product", "sellers"])
def test_a_human_check_at_the_second_result_ends_the_search_at_once(pages: SavedPages, checked_url: str) -> None:
    has_products(pages, 1, 2, 3)
    pages.fail(checked_url, HUMAN_CHECK)

    result = MercadoLivreConnector(pages).search(QUERY)

    assert result == Err(HUMAN_CHECK)
    assert pages.reads[:3] == [SEARCH_URL, product_url(1), f"{product_url(1)}/s"]
    assert pages.reads[-1] == checked_url
    assert product_url(3) not in pages.reads


def test_a_human_check_on_a_later_sellers_page_reads_no_further_one(pages: SavedPages) -> None:
    pages.serve(SELLERS_URL, sellers_page(offer(1), offer(2), total=9))
    second = f"{SELLERS_URL}?page=2"
    pages.fail(second, HUMAN_CHECK)
    connector = MercadoLivreConnector(pages)

    assert connector.search(QUERY) == Err(HUMAN_CHECK)
    assert pages.reads == [SEARCH_URL, PRODUCT_URL, SELLERS_URL, second]


@pytest.mark.parametrize("known", [listing(4000000001), ITEM_LISTING], ids=["catalog", "item"])
def test_a_human_check_in_a_refresh_is_passed_on(pages: SavedPages, known: Listing) -> None:
    for url in (SELLERS_URL, ITEM_URL):
        pages.fail(url, HUMAN_CHECK)

    assert MercadoLivreConnector(pages).refresh(known) == Err(HUMAN_CHECK)
    assert len(pages.reads) == 1


# Port methods that read nothing


def test_a_shipping_quote_runs_the_calculator_script_and_reads_no_other_page(pages: SavedPages) -> None:
    pages.serve_script(mercado_livre_page("shipping_quote"))
    url = "https://www.example.com.br/produto/1"
    connector = MercadoLivreConnector(pages)

    result = connector.shipping_quote((BasketItem(listing(1).key, 2, url),), Cep("70000001"))

    assert result == Ok(ShippingQuote(Money.of("39.90"), 4))
    assert pages.reads == []
    (script,) = pages.scripts
    assert script.steps[0] == OpenPage(url)
