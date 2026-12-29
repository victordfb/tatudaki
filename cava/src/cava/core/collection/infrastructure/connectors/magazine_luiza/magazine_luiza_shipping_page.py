"""Magazine Luiza's shipping calculator: one seller's items go into the bag, which answers for a CEP.

The layout is an assumption: nobody has compared these selectors with the real bag. A page that does not match
fails as `unreadable`, and never gives a fee.
"""

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.shipping import BasketItem, Cep
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_product_page import (
    MAGAZINE_LUIZA_ID,
)
from cava.core.collection.infrastructure.connectors.shipping_calculator_page import (
    CalculatorLayout,
    Marker,
    cart_script,
    quote_page_parser,
)
from cava.core.shared_kernel.result import Err, Result

LAYOUT = CalculatorLayout(
    cart_url="https://www.magazineluiza.com.br/sacola/",
    quantity_field="input[data-testid='quantity-input']",
    add_to_cart_button="button[data-testid='bagButton']",
    cep_field="input[data-testid='cep-input']",
    calculate_button="button[data-testid='cep-submit']",
    result_selector="[data-testid='freight-quote'], [data-testid='freight-unavailable']",
    fee=Marker("data-testid", "freight-quote-price"),
    delivery_time=Marker("data-testid", "freight-quote-deadline"),
    not_delivered=Marker("data-testid", "freight-unavailable"),
)

parse_quote_page = quote_page_parser(LAYOUT)


def calculator_script(basket: tuple[BasketItem, ...], cep: Cep) -> Result[CalculatorScript, ConnectorFailure]:
    """Magazine Luiza ships each seller's items apart, so a quote covers one seller's items."""
    if len({item.listing_key.seller_external_id for item in basket}) > 1:
        return Err(ConnectorFailure(FailureKind.UNEXPECTED, "a Magazine Luiza quote covers the items of one seller"))
    return cart_script(MAGAZINE_LUIZA_ID, LAYOUT, basket, cep)
