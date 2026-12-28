"""Pichau's shipping calculator: the basket goes into the cart, which answers for a CEP.

The layout is an assumption: nobody has compared these selectors with the real cart. A page that does not match
fails as `unreadable`, and never gives a fee.
"""

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.connectors.pichau.pichau_product_page import PICHAU_ID
from cava.core.collection.infrastructure.connectors.shipping_calculator_page import (
    CalculatorLayout,
    Marker,
    cart_script,
    quote_page_parser,
)
from cava.core.shared_kernel.result import Result

LAYOUT = CalculatorLayout(
    cart_url="https://www.pichau.com.br/cart",
    quantity_field="input.product-quantity",
    add_to_cart_button="button.add-to-cart",
    cep_field="input.shipping-cep",
    calculate_button="button.shipping-calculate",
    result_selector=".shipping-quote, .shipping-quote-unavailable",
    fee=Marker("class", "shipping-quote-price"),
    delivery_time=Marker("class", "shipping-quote-deadline"),
    not_delivered=Marker("class", "shipping-quote-unavailable"),
)

parse_quote_page = quote_page_parser(LAYOUT)


def calculator_script(basket: tuple[BasketItem, ...], cep: Cep) -> Result[CalculatorScript, ConnectorFailure]:
    return cart_script(PICHAU_ID, LAYOUT, basket, cep)
