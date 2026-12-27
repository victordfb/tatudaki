from datetime import datetime

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.domain.observation import ListingGone
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import ClosedOffer, Offer
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_sellers_page import (
    SellersPage,
    parse_sellers_page,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import mercado_livre_page
from tests.mercado_livre_pages import (
    ITEM_URL,
    PRODUCT_URL,
    SELLERS_TWO,
    SELLERS_URL,
    SITE,
    offer,
    sellers_page,
    with_state,
)

LOADED_AT = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)


def loaded(html: str, *, url: str = SELLERS_URL, final_url: str | None = None, status: int = 200) -> LoadedPage:
    return LoadedPage(url, final_url or url, status, html, LOADED_AT)


def read(html: str) -> SellersPage:
    result = parse_sellers_page(loaded(html))
    assert isinstance(result, Ok), result
    assert isinstance(result.value, SellersPage)
    return result.value


def readable(page: SellersPage) -> list[str]:
    return [listed.offer.value.item_id for listed in page.offers if isinstance(listed.offer, Ok)]


def problem(page: LoadedPage) -> str:
    result = parse_sellers_page(page)
    assert isinstance(result, Err), result
    assert result.error.kind is FailureKind.UNREADABLE
    assert result.error.detail.startswith(f"{page.requested_url}: ")
    return result.error.detail


def test_the_saved_page_with_two_sellers() -> None:
    page = read(SELLERS_TWO)

    offers = [listed.offer.value for listed in page.offers if isinstance(listed.offer, Ok)]
    assert page.total == 2
    assert all(listed.seen_at == LOADED_AT for listed in page.offers)
    assert [
        (found.item_id, found.seller.external_id, found.seller.public_name, found.prices.card, found.prices.pix)
        for found in offers
        if isinstance(found, Offer)
    ] == [
        ("MLB4000000001", "1001", "ABC", Money.of("1020.00"), None),
        ("MLB4000000002", "1002", "XYZ", Money.of("1035.00"), None),
    ]


def test_an_unreadable_offer_does_not_hide_the_others() -> None:
    page = read(sellers_page(offer(1), offer(2, quantity=-1), None, offer(4), total=4))

    assert readable(page) == ["MLB1", "MLB4"]
    assert [listed.item_id for listed in page.offers] == ["MLB1", "MLB2", None, "MLB4"]


def test_an_offer_without_a_status_is_active_and_a_closed_one_is_kept_apart() -> None:
    page = read(sellers_page(offer(1), offer(2, status="closed")))

    assert [type(listed.offer.value) for listed in page.offers if isinstance(listed.offer, Ok)] == [Offer, ClosedOffer]


def test_the_visible_pix_price_must_be_in_the_data() -> None:
    page = read(sellers_page(offer(1, 1020), offer(2, 1035), text="R$ 1.020,00 no Pix"))

    assert readable(page) == ["MLB2"]


@pytest.mark.parametrize(
    "text",
    [
        "<s>R$ 1.020,00</s> no Pix",
        f'<a href="{SITE}/outro/p/MLB9">R$ 1.020,00 no Pix</a>',
        "Cupom de R$ 50 OFF",
        "12x de R$ 1.020,00 sem juros",
    ],
)
def test_text_about_something_else_changes_nothing(text: str) -> None:
    assert read(sellers_page(offer(1, 1020), text=text)) == read(sellers_page(offer(1, 1020)))


def test_an_empty_list_is_an_answer() -> None:
    assert read(sellers_page()) == SellersPage((), 0)


@pytest.mark.parametrize("results", [None, {}, "x", 5, True])
def test_the_results_must_be_a_list(results: object) -> None:
    state = {"initialState": {"sellers": {"results": results, "paging": {"total": 1}}}}

    assert "results" in problem(loaded(with_state(SELLERS_TWO, state)))


@pytest.mark.parametrize("total", [None, -1, 1.5, "2", True, [], {}, 1])
def test_the_total_must_be_a_number_that_fits_the_page(total: object) -> None:
    state = {"initialState": {"sellers": {"results": [offer(1), offer(2)], "paging": {"total": total}}}}

    assert "paging.total" in problem(loaded(with_state(SELLERS_TWO, state)))


@pytest.mark.parametrize(("results", "total"), [([], -1), ([], False), ([offer(1)], True)])
def test_a_total_that_only_looks_right_is_refused(results: list[object], total: object) -> None:
    state = {"initialState": {"sellers": {"results": results, "paging": {"total": total}}}}

    assert "paging.total" in problem(loaded(with_state(SELLERS_TWO, state)))


@pytest.mark.parametrize("state", [None, [], "x", {}, {"initialState": None}, {"initialState": {"sellers": []}}])
def test_a_page_without_the_data_is_unreadable(state: object) -> None:
    problem(loaded(with_state(SELLERS_TWO, state)))


@pytest.mark.parametrize("html", ["", "<p>MARKER</p>", mercado_livre_page("verification")])
def test_a_page_that_is_not_a_sellers_page_is_unreadable(html: str) -> None:
    assert "MARKER" not in problem(loaded(html))


@pytest.mark.parametrize(
    "final_url",
    [
        f"{SITE}/p/MLB99999/s",
        PRODUCT_URL,
        ITEM_URL,
        f"{SITE}/gz/account-verification",
        "https://www.example.com/p/MLB21621/s",
    ],
)
@pytest.mark.parametrize("status", [200, 404])
def test_a_page_reached_by_a_redirect_elsewhere_is_unreadable(final_url: str, status: int) -> None:
    problem(loaded(SELLERS_TWO, final_url=final_url, status=status))


def test_the_same_product_under_a_longer_address_is_accepted() -> None:
    result = parse_sellers_page(loaded(SELLERS_TWO, final_url=f"{SITE}/processador/p/MLB21621/s?x=1"))

    assert isinstance(result, Ok)


@pytest.mark.parametrize("status", [404, 410])
def test_a_page_that_does_not_exist_is_gone(status: int) -> None:
    assert parse_sellers_page(loaded("", status=status)) == Ok(ListingGone())
