"""The flow every source's shipping calculator shares: put the basket in a cart, give the CEP, read the answer.

Each source supplies a `CalculatorLayout`. Every selector in it is an assumption about a page that nobody has
observed yet; a wrong one makes the read fail as `unreadable` or `timeout`, never gives a fee (Q48 R11).
"""

from collections.abc import Callable
from dataclasses import dataclass

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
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
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.collection.infrastructure.connectors.shipping_quote_text import (
    business_days_of,
    fee_of,
    says_not_delivered,
)
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class Marker:
    """How a page marks an element, by one attribute: `("id", "frete-valor")` or `("class", "price")`."""

    attribute: str
    value: str

    def matches(self, element: HtmlElement) -> bool:
        found = element.attributes.get(self.attribute)
        if found is None:
            return False
        return self.value in found.split() if self.attribute == "class" else found == self.value


@dataclass(frozen=True, slots=True)
class CalculatorLayout:
    """Selectors of the cart steps and markers of the answer."""

    cart_url: str
    quantity_field: str
    add_to_cart_button: str
    cep_field: str
    calculate_button: str
    result_selector: str  # what to wait for once the calculation is asked for
    fee: Marker
    delivery_time: Marker
    not_delivered: Marker


def cart_script(
    source_id: SourceId, layout: CalculatorLayout, basket: tuple[BasketItem, ...], cep: Cep
) -> Result[CalculatorScript, ConnectorFailure]:
    if not basket:
        return Err(ConnectorFailure(FailureKind.UNEXPECTED, "a shipping quote needs at least one item"))
    if any(item.listing_key.source_id != source_id for item in basket):
        return Err(
            ConnectorFailure(FailureKind.UNEXPECTED, f"a basket has an item that {source_id.value} does not sell")
        )
    steps: list[OpenPage | Fill | Click | WaitFor] = []
    for item in basket:
        steps += [
            OpenPage(item.url),
            Fill(layout.quantity_field, str(item.quantity)),
            Click(layout.add_to_cart_button),
        ]
    steps += [
        OpenPage(layout.cart_url, wait_for=layout.cep_field),
        Fill(layout.cep_field, cep.digits),
        Click(layout.calculate_button),
        WaitFor(layout.result_selector),
    ]
    return Ok(CalculatorScript(tuple(steps)))


def quote_page_parser(
    layout: CalculatorLayout,
) -> Callable[[LoadedPage], Result[ShippingQuote | None, ConnectorFailure]]:
    def parse(page: LoadedPage) -> Result[ShippingQuote | None, ConnectorFailure]:
        return _read_quote(layout, page).map_err(
            lambda problem: ConnectorFailure(FailureKind.UNREADABLE, f"{page.final_url}: {problem}")
        )

    return parse


def _read_quote(layout: CalculatorLayout, page: LoadedPage) -> Result[ShippingQuote | None, str]:
    """A fee comes only from the one element that the layout marks as the fee; a missing one is an error."""
    document = HtmlDocument.parse(page.html)
    elements = list(document.main.descendants())
    fees = _texts_of(elements, layout.fee)
    refusals = _texts_of(elements, layout.not_delivered)
    if refusals and fees:
        return Err("the page shows both a fee and that there is no delivery")
    if refusals:
        return Ok(None) if all(says_not_delivered(text) for text in refusals) else Err("an unknown delivery refusal")
    if not fees:
        return Err("the page has no shipping quote element")
    if len(set(fees)) > 1:
        return Err("the page shows different shipping fees")
    fee = fee_of(fees[0])
    if fee is None:
        return Err("the shipping quote element has no fee that can be read")
    times = set(_texts_of(elements, layout.delivery_time))
    days = {business_days_of(text) for text in times}
    return Ok(ShippingQuote(fee, days.pop() if len(days) == 1 else None))


def _texts_of(elements: list[HtmlElement], marker: Marker) -> list[str]:
    return [" ".join(element.text_blocks()) for element in elements if marker.matches(element)]
