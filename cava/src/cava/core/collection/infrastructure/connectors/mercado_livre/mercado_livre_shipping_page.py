"""Mercado Livre's shipping calculator: one seller's items go into the cart, which answers for a CEP.

The layout is an assumption: nobody has compared these selectors with the real cart. A page that does not match
fails as `unreadable`, and never gives a fee.
"""

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.connectors.mercado_livre.mercado_livre_offer import MERCADO_LIVRE_ID
from cava.core.collection.infrastructure.connectors.shipping_calculator_page import (
    CalculatorLayout,
    Marker,
    cart_script,
    quote_page_parser,
)
from cava.core.shared_kernel.result import Err, Result

LAYOUT = CalculatorLayout(
    cart_url="https://www.mercadolivre.com.br/carrinho",
    quantity_field="input.andes-quantity-picker__input",
    add_to_cart_button="button.add-to-cart",
    cep_field="input.shipping-calculator__cep",
    calculate_button="button.shipping-calculator__submit",
    result_selector=".shipping-calculator__result, .shipping-calculator__unavailable",
    fee=Marker("class", "shipping-calculator__price"),
    delivery_time=Marker("class", "shipping-calculator__eta"),
    not_delivered=Marker("class", "shipping-calculator__unavailable"),
)

parse_quote_page = quote_page_parser(LAYOUT)


def calculator_script(basket: tuple[BasketItem, ...], cep: Cep) -> Result[CalculatorScript, ConnectorFailure]:
    """The shipping of a marketplace is charged per seller, so a quote covers one seller's items."""
    if len({item.listing_key.seller_external_id for item in basket}) > 1:
        return Err(ConnectorFailure(FailureKind.UNEXPECTED, "a Mercado Livre quote covers the items of one seller"))
    return cart_script(MERCADO_LIVRE_ID, LAYOUT, basket, cep)
