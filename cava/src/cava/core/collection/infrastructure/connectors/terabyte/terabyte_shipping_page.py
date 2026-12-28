"""Terabyte's shipping calculator: the basket goes into the cart, which answers for a CEP.

The layout is an assumption: nobody has compared these selectors with the real cart. A page that does not match
fails as `unreadable`, and never gives a fee.
"""

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.connectors.shipping_calculator_page import (
    CalculatorLayout,
    Marker,
    cart_script,
    quote_page_parser,
)
from cava.core.collection.infrastructure.connectors.terabyte.terabyte_product_page import TERABYTE_ID
from cava.core.shared_kernel.result import Result

LAYOUT = CalculatorLayout(
    cart_url="https://www.terabyteshop.com.br/carrinho",
    quantity_field="#quantidade",
    add_to_cart_button="#btn-comprar",
    cep_field="#cep-frete",
    calculate_button="#calcular-frete",
    result_selector="#frete-resultado, #frete-indisponivel",
    fee=Marker("id", "frete-valor"),
    delivery_time=Marker("id", "frete-prazo"),
    not_delivered=Marker("id", "frete-indisponivel"),
)

parse_quote_page = quote_page_parser(LAYOUT)


def calculator_script(basket: tuple[BasketItem, ...], cep: Cep) -> Result[CalculatorScript, ConnectorFailure]:
    return cart_script(TERABYTE_ID, LAYOUT, basket, cep)
