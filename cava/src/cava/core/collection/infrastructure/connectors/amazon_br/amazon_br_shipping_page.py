"""Amazon BR's shipping calculator: one seller's items go into the cart, which answers for a CEP.

The layout is an assumption: nobody has compared these selectors with the real cart. A page that does not match
fails as `unreadable`, and never gives a fee.
"""

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_product_page import AMAZON_BR_ID
from cava.core.collection.infrastructure.connectors.shipping_calculator_page import (
    CalculatorLayout,
    Marker,
    cart_script,
    quote_page_parser,
)
from cava.core.shared_kernel.result import Err, Result

LAYOUT = CalculatorLayout(
    cart_url="https://www.amazon.com.br/gp/cart/view.html",
    quantity_field="input[name='quantity']",
    add_to_cart_button="#add-to-cart-button",
    cep_field="input#cep-input",
    calculate_button="button#cep-submit",
    result_selector=".delivery-quote, .delivery-unavailable",
    fee=Marker("class", "delivery-quote-price"),
    delivery_time=Marker("class", "delivery-quote-deadline"),
    not_delivered=Marker("class", "delivery-unavailable"),
)

parse_quote_page = quote_page_parser(LAYOUT)


def calculator_script(basket: tuple[BasketItem, ...], cep: Cep) -> Result[CalculatorScript, ConnectorFailure]:
    """Amazon ships each seller's items apart, so a quote covers one seller's items."""
    if len({item.listing_key.seller_external_id for item in basket}) > 1:
        return Err(ConnectorFailure(FailureKind.UNEXPECTED, "an Amazon BR quote covers the items of one seller"))
    return cart_script(AMAZON_BR_ID, LAYOUT, basket, cep)
