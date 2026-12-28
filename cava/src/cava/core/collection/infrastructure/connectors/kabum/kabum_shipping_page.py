"""Kabum's shipping calculator: the basket goes into the cart, which answers for a CEP.

The layout is an assumption: nobody has compared these selectors with the real cart. A page that does not match
fails as `unreadable`, and never gives a fee.
"""

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.connectors.kabum.kabum_product_page import KABUM_ID
from cava.core.collection.infrastructure.connectors.shipping_calculator_page import (
    CalculatorLayout,
    Marker,
    cart_script,
    quote_page_parser,
)
from cava.core.shared_kernel.result import Result

LAYOUT = CalculatorLayout(
    cart_url="https://www.kabum.com.br/carrinho",
    quantity_field="input[data-testid='product-quantity']",
    add_to_cart_button="button[data-testid='add-to-cart']",
    cep_field="input[data-testid='shipping-cep']",
    calculate_button="button[data-testid='shipping-calculate']",
    result_selector="[data-testid='shipping-result'], [data-testid='shipping-unavailable']",
    fee=Marker("data-testid", "shipping-price"),
    delivery_time=Marker("data-testid", "shipping-deadline"),
    not_delivered=Marker("data-testid", "shipping-unavailable"),
)

parse_quote_page = quote_page_parser(LAYOUT)


def calculator_script(basket: tuple[BasketItem, ...], cep: Cep) -> Result[CalculatorScript, ConnectorFailure]:
    return cart_script(KABUM_ID, LAYOUT, basket, cep)
