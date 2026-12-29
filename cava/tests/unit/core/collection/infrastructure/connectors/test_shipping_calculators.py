"""The shipping calculator of each of the six sources, read from hand-made saved pages (R3, R11).

The layouts are assumptions, so these pages only show that the parsers read the markers the sources declare
and that anything else is an `unreadable` failure and never a fee.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import ListingKey
from cava.core.collection.domain.shipping import BasketItem, Cep, ShippingQuote
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.calculator_script import (
    CalculatorScript,
    Click,
    Fill,
    OpenPage,
    WaitFor,
)
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.amazon_br import amazon_br_shipping_page
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_connector import AmazonBrConnector
from cava.core.collection.infrastructure.connectors.kabum import kabum_shipping_page
from cava.core.collection.infrastructure.connectors.kabum.kabum_connector import KabumConnector
from cava.core.collection.infrastructure.connectors.magazine_luiza import magazine_luiza_shipping_page
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_connector import (
    MagazineLuizaConnector,
)
from cava.core.collection.infrastructure.connectors.mercado_livre import mercado_livre_shipping_page
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_connector import (
    MercadoLivreConnector,
)
from cava.core.collection.infrastructure.connectors.pichau import pichau_shipping_page
from cava.core.collection.infrastructure.connectors.pichau.pichau_connector import PichauConnector
from cava.core.collection.infrastructure.connectors.product_pages_connector import (
    ProductPagesConnector,
    SourcePages,
)
from cava.core.collection.infrastructure.connectors.terabyte import terabyte_shipping_page
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_connector import TerabyteConnector
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import SavedPages

FIXTURES = Path(__file__).resolve().parents[5] / "fixtures"
CEP = Cep("70000001")
type Basket = tuple[BasketItem, ...]


@dataclass(frozen=True)
class Calculator:
    name: str
    folder: str
    source_id: SourceId
    seller: str
    site: str
    make_connector: Callable[[Any], ProductPagesConnector]
    parse_quote_page: Callable[[LoadedPage], Result[ShippingQuote | None, ConnectorFailure]]
    calculator_script: Callable[[Basket, Cep], Result[CalculatorScript, ConnectorFailure]]

    def page(self, name: str) -> str:
        return (FIXTURES / self.folder / f"{name}.html").read_text(encoding="utf-8")

    def item(self, external_id: str = "520369", quantity: int = 1, seller: str | None = None) -> BasketItem:
        key = ListingKey(self.source_id, seller or self.seller, external_id)
        return BasketItem(key, quantity, f"{self.site}/produto/{external_id}")

    def loaded(self, name: str) -> LoadedPage:
        pages = SavedPages()
        url = f"{self.site}/carrinho"
        return LoadedPage(url, url, 200, self.page(name), pages.loaded_at)


CALCULATORS = [
    Calculator(
        "Kabum",
        "kabum",
        SourceId("kabum"),
        "kabum",
        "https://www.kabum.com.br",
        KabumConnector,
        kabum_shipping_page.parse_quote_page,
        kabum_shipping_page.calculator_script,
    ),
    Calculator(
        "Pichau",
        "pichau",
        SourceId("pichau"),
        "pichau",
        "https://www.pichau.com.br",
        PichauConnector,
        pichau_shipping_page.parse_quote_page,
        pichau_shipping_page.calculator_script,
    ),
    Calculator(
        "Terabyte",
        "terabyte",
        SourceId("terabyte"),
        "terabyte",
        "https://www.terabyteshop.com.br",
        TerabyteConnector,
        terabyte_shipping_page.parse_quote_page,
        terabyte_shipping_page.calculator_script,
    ),
    Calculator(
        "Mercado Livre",
        "mercado_livre",
        SourceId("mercado-livre"),
        "1100",
        "https://www.mercadolivre.com.br",
        MercadoLivreConnector,
        mercado_livre_shipping_page.parse_quote_page,
        mercado_livre_shipping_page.calculator_script,
    ),
    Calculator(
        "Amazon BR",
        "amazon_br",
        SourceId("amazon-br"),
        "A2EXAMPLE0001",
        "https://www.amazon.com.br",
        AmazonBrConnector,
        amazon_br_shipping_page.parse_quote_page,
        amazon_br_shipping_page.calculator_script,
    ),
    Calculator(
        "Magazine Luiza",
        "magazine_luiza",
        SourceId("magazine-luiza"),
        "magazine-luiza",
        "https://www.magazineluiza.com.br",
        MagazineLuizaConnector,
        magazine_luiza_shipping_page.parse_quote_page,
        magazine_luiza_shipping_page.calculator_script,
    ),
]

every_source = pytest.mark.parametrize("calculator", CALCULATORS, ids=lambda calculator: calculator.folder)


def read(calculator: Calculator, name: str) -> Result[ShippingQuote | None, ConnectorFailure]:
    pages = SavedPages()
    pages.serve_script(calculator.page(name))
    return calculator.make_connector(pages).shipping_quote((calculator.item(),), CEP)


def unreadable_detail(calculator: Calculator, name: str) -> str:
    result = read(calculator, name)
    assert isinstance(result, Err), result
    assert result.error.kind is FailureKind.UNREADABLE
    return result.error.detail


# R3: what the saved pages say


@every_source
def test_a_fee_and_business_days_are_read(calculator: Calculator) -> None:
    assert read(calculator, "shipping_quote") == Ok(ShippingQuote(Money.of("39.90"), 4))


@every_source
def test_a_range_of_days_gives_the_later_day(calculator: Calculator) -> None:
    assert read(calculator, "shipping_range") == Ok(ShippingQuote(Money.of("39.90"), 6))


@every_source
def test_free_shipping_in_the_quote_element_is_a_zero_fee(calculator: Calculator) -> None:
    assert read(calculator, "shipping_free") == Ok(ShippingQuote(Money.zero(), 2))


@every_source
def test_a_fee_without_days_has_no_estimate(calculator: Calculator) -> None:
    assert read(calculator, "shipping_no_days") == Ok(ShippingQuote(Money.of("39.90"), None))


@every_source
def test_days_that_are_not_business_days_are_not_taken(calculator: Calculator) -> None:
    assert read(calculator, "shipping_calendar_days") == Ok(ShippingQuote(Money.of("39.90"), None))


@every_source
def test_a_page_that_does_not_deliver_to_the_cep_is_no_quote(calculator: Calculator) -> None:
    assert read(calculator, "shipping_unavailable") == Ok(None)


# R11: a parsing mistake is never a wrong fee


@every_source
def test_a_page_without_the_quote_element_is_unreadable_even_with_a_fee_in_the_text(
    calculator: Calculator,
) -> None:
    detail = unreadable_detail(calculator, "shipping_unreadable")

    assert "no shipping quote element" in detail


@every_source
def test_a_zero_amount_is_never_taken_as_free_shipping(calculator: Calculator) -> None:
    unreadable_detail(calculator, "shipping_zero")


@every_source
def test_two_different_fees_are_unreadable(calculator: Calculator) -> None:
    unreadable_detail(calculator, "shipping_two_fees")


@every_source
def test_a_fee_together_with_a_refusal_is_unreadable(calculator: Calculator) -> None:
    unreadable_detail(calculator, "shipping_fee_and_refusal")


@every_source
def test_a_quote_element_with_no_amount_is_unreadable(calculator: Calculator) -> None:
    unreadable_detail(calculator, "shipping_garbage_fee")


@every_source
def test_a_page_with_no_content_at_all_is_unreadable(calculator: Calculator) -> None:
    page = LoadedPage(f"{calculator.site}/carrinho", f"{calculator.site}/carrinho", 200, "", SavedPages().loaded_at)

    result = calculator.parse_quote_page(page)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE


@every_source
def test_the_detail_of_an_unreadable_page_names_the_address_and_holds_no_page_text(calculator: Calculator) -> None:
    detail = unreadable_detail(calculator, "shipping_unreadable")

    assert calculator.site in detail
    assert "Informe o CEP" not in detail
    assert "Subtotal" not in detail


@every_source
def test_a_fee_written_outside_the_marked_element_is_ignored_when_the_marked_one_is_there(
    calculator: Calculator,
) -> None:
    result = read(calculator, "shipping_quote")

    assert result == Ok(ShippingQuote(Money.of("39.90"), 4))  # the page also says "Subtotal: R$ 1.299,90"


# R3: the connector flow


@every_source
def test_the_script_has_the_product_urls_and_only_the_cep_of_the_call(calculator: Calculator) -> None:
    pages = SavedPages()
    pages.serve_script(calculator.page("shipping_quote"))
    basket = (calculator.item("111", 2), calculator.item("222", 1))

    calculator.make_connector(pages).shipping_quote(basket, CEP)

    (script,) = pages.scripts
    opened = [step.url for step in script.steps if isinstance(step, OpenPage)]
    assert opened[:2] == [item.url for item in basket]
    texts = [step.text for step in script.steps if isinstance(step, Fill)]
    assert texts == ["2", "1", CEP.digits]
    assert isinstance(script.steps[-1], WaitFor)
    assert any(isinstance(step, Click) for step in script.steps)


@every_source
def test_the_script_never_goes_beyond_the_calculator(calculator: Calculator) -> None:
    script = calculator.calculator_script((calculator.item(),), CEP)

    assert isinstance(script, Ok)
    selectors = " ".join(
        step.selector for step in script.value.steps if isinstance(step, Click | Fill | WaitFor)
    ).lower()
    addresses = [step.url.lower() for step in script.value.steps if isinstance(step, OpenPage)]
    for forbidden in ("checkout", "login", "finalizar", "pagamento", "entrar"):
        assert forbidden not in selectors
        assert all(forbidden not in address for address in addresses)


@every_source
def test_another_cep_does_not_appear_in_the_script(calculator: Calculator) -> None:
    script = calculator.calculator_script((calculator.item(),), Cep("70100000"))

    assert isinstance(script, Ok)
    texts = [step.text for step in script.value.steps if isinstance(step, Fill)]
    assert "70100000" in texts
    assert "70000001" not in texts


@every_source
def test_an_empty_basket_is_refused_without_running_anything(calculator: Calculator) -> None:
    pages = SavedPages()
    pages.serve_script(calculator.page("shipping_quote"))

    result = calculator.make_connector(pages).shipping_quote((), CEP)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNEXPECTED
    assert pages.scripts == []
    assert pages.reads == []


@every_source
def test_a_basket_of_another_source_is_refused(calculator: Calculator) -> None:
    foreign = BasketItem(ListingKey(SourceId("elsewhere"), "s", "1"), 1, "https://elsewhere.example/1")
    pages = SavedPages()
    pages.serve_script(calculator.page("shipping_quote"))

    result = calculator.make_connector(pages).shipping_quote((foreign,), CEP)

    assert isinstance(result, Err)
    assert pages.scripts == []


@every_source
@pytest.mark.parametrize("kind", list(FailureKind))
def test_a_failure_of_the_script_is_passed_on_unchanged(calculator: Calculator, kind: FailureKind) -> None:
    pages = SavedPages()
    pages.fail_script(ConnectorFailure(kind, "why"))

    result = calculator.make_connector(pages).shipping_quote((calculator.item(),), CEP)

    assert result == Err(ConnectorFailure(kind, "why"))


@every_source
def test_a_quote_only_runs_a_script_and_never_reads_a_plain_page(calculator: Calculator) -> None:
    pages = SavedPages()
    pages.serve_script(calculator.page("shipping_quote"))

    calculator.make_connector(pages).shipping_quote((calculator.item(),), CEP)

    assert pages.reads == []
    assert len(pages.scripts) == 1


def test_a_source_with_no_calculator_is_a_failure_and_not_a_refusal_to_deliver() -> None:
    def never(_: LoadedPage) -> Result[Any, ConnectorFailure]:
        raise AssertionError("no page is read")

    pages = SourcePages("Shop", lambda query: "", never, never)
    connector = ProductPagesConnector(SavedPages(), pages)
    item = BasketItem(ListingKey(SourceId("shop"), "s", "1"), 1, "https://shop.example/1")

    result = connector.shipping_quote((item,), CEP)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNEXPECTED


# Mercado Livre


def test_a_mercado_livre_basket_of_one_seller_is_accepted() -> None:
    calculator = CALCULATORS[3]
    basket = (calculator.item("1", seller="1100"), calculator.item("2", seller="1100"))

    assert isinstance(calculator.calculator_script(basket, CEP), Ok)


def test_a_mercado_livre_basket_of_two_sellers_is_refused() -> None:
    calculator = CALCULATORS[3]
    pages = SavedPages()
    pages.serve_script(calculator.page("shipping_quote"))
    basket = (calculator.item("1", seller="1100"), calculator.item("2", seller="2200"))

    result = calculator.make_connector(pages).shipping_quote(basket, CEP)

    assert isinstance(result, Err)
    assert "one seller" in result.error.detail
    assert pages.scripts == []


def test_an_amazon_br_basket_of_one_seller_is_accepted() -> None:
    calculator = CALCULATORS[4]
    basket = (calculator.item("B0CXAMD760"), calculator.item("B0CEXAMP02"))

    assert isinstance(calculator.calculator_script(basket, CEP), Ok)


def test_an_amazon_br_basket_of_two_sellers_is_refused() -> None:
    calculator = CALCULATORS[4]
    pages = SavedPages()
    pages.serve_script(calculator.page("shipping_quote"))
    basket = (calculator.item("B0CXAMD760", seller="amazon-br"), calculator.item("B0CXAMD760", seller="A2EXAMPLE0001"))

    result = calculator.make_connector(pages).shipping_quote(basket, CEP)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNEXPECTED
    assert "one seller" in result.error.detail
    assert pages.scripts == []


def test_a_magazine_luiza_basket_of_one_seller_is_accepted() -> None:
    calculator = CALCULATORS[5]
    basket = (calculator.item("ghe0ba2bj1"), calculator.item("kc5de7e3gb"))

    assert isinstance(calculator.calculator_script(basket, CEP), Ok)


def test_a_magazine_luiza_basket_of_two_sellers_is_refused() -> None:
    calculator = CALCULATORS[5]
    pages = SavedPages()
    pages.serve_script(calculator.page("shipping_quote"))
    basket = (
        calculator.item("ghe0ba2bj1", seller="magazine-luiza"),
        calculator.item("ghe0ba2bj1", seller="loja-exemplo"),
    )

    result = calculator.make_connector(pages).shipping_quote(basket, CEP)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNEXPECTED
    assert "one seller" in result.error.detail
    assert pages.scripts == []


@pytest.mark.parametrize("calculator", CALCULATORS[:3], ids=lambda calculator: calculator.folder)
def test_other_sources_may_quote_items_of_different_sellers(calculator: Calculator) -> None:
    basket = (calculator.item("1", seller="a"), calculator.item("2", seller="b"))

    assert isinstance(calculator.calculator_script(basket, CEP), Ok)


# The layouts stay distinguishable from each other


def test_each_source_declares_markers_of_its_own() -> None:
    layouts = [
        kabum_shipping_page.LAYOUT,
        pichau_shipping_page.LAYOUT,
        terabyte_shipping_page.LAYOUT,
        mercado_livre_shipping_page.LAYOUT,
        amazon_br_shipping_page.LAYOUT,
        magazine_luiza_shipping_page.LAYOUT,
    ]

    assert len({layout.fee for layout in layouts}) == 6
    assert len({layout.cart_url for layout in layouts}) == 6
    for layout in layouts:
        assert len({layout.fee, layout.delivery_time, layout.not_delivered}) == 3


def test_a_marker_of_class_matches_one_word_of_the_attribute_and_others_match_exactly() -> None:
    from cava.core.collection.infrastructure.connectors.html_document import HtmlElement
    from cava.core.collection.infrastructure.connectors.shipping_calculator_page import Marker

    assert Marker("class", "price").matches(HtmlElement("span", {"class": "big price"}))
    assert not Marker("class", "price").matches(HtmlElement("span", {"class": "big pricey"}))
    assert Marker("id", "price").matches(HtmlElement("span", {"id": "price"}))
    assert not Marker("id", "price").matches(HtmlElement("span", {"id": "price-2"}))
    assert not Marker("id", "price").matches(HtmlElement("span", {}))
