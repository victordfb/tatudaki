import re
from dataclasses import dataclass
from http import HTTPStatus
from urllib.parse import urljoin, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.embedded_data import (
    identifier_of,
    parse_json,
    price_of,
    structured_product_of,
    text_of,
    value_at,
)
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument
from cava.core.collection.infrastructure.connectors.product_page_rules import (
    ShownPrice,
    condition_of,
    is_declared_out_of_stock,
    labelled_identifiers,
    limit_per_customer,
    prices_of,
    structured_identifiers,
    text_of_the_product,
)
from cava.core.shared_kernel.result import Err, Ok, Result

KABUM_ID = SourceId("kabum")

_KABUM_SELLER = Seller(KABUM_ID.value, "KaBuM!")
_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_PRODUCT_PATH = re.compile(r"/produto/(?P<id>[0-9]+)(?:/[^/\s\ud800-\udfff]*)?/?")

_NOT_FOUND = re.compile(r"\W*(?:ops\W+)?produto não encontrado\b", re.IGNORECASE)
_SOLD_OUT = re.compile(r"(?:produto )?esgotado[.!]?", re.IGNORECASE)
_MEMBER_PROGRAMME = re.compile(r"\bprime\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ProductAddress:
    host: str
    external_id: str
    url: str  # without query string and fragment


def product_address_of(url: str, base_url: str = "") -> ProductAddress | None:
    try:
        parts = urlsplit(urljoin(base_url, url.strip()))
    except ValueError:  # such as an unclosed "[" in the host
        return None
    path = _PRODUCT_PATH.fullmatch(parts.path)
    if path is None or parts.scheme not in ("http", "https"):
        return None
    return ProductAddress(parts.netloc.lower(), path["id"], f"{parts.scheme}://{parts.netloc}{parts.path}")


def parse_product_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    """Reads the data embedded in the page. Missing or contradictory data is a failure, never a guess."""
    return _read_page(page).map_err(
        lambda problem: ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}")
    )


def _read_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, str]:
    if page.status in _GONE_STATUSES:
        return Ok(ListingGone())
    requested, address = product_address_of(page.requested_url), product_address_of(page.final_url)
    if requested is None or address is None:
        return Err("the address did not lead to a product page")
    if (requested.host, requested.external_id) != (address.host, address.external_id):
        return Err("the address led to another product")
    document = HtmlDocument.parse(page.html)
    own_text = text_of_the_product(document, lambda href: _is_another_product(href, address))
    product = value_at(parse_json(document.script_by_id("__NEXT_DATA__")), "props", "pageProps", "product")
    if not isinstance(product, dict):
        if any(_NOT_FOUND.match(block) for block in own_text):
            return Ok(ListingGone())
        return Err("props.pageProps.product is missing from __NEXT_DATA__")
    return _read_product(product, structured_product_of(document), own_text, address, page)


def _read_product(
    product: object, structured: object, own_text: tuple[str, ...], address: ProductAddress, page: LoadedPage
) -> Result[ObservedListing, str]:
    if identifier_of(value_at(product, "code")) != address.external_id:
        return Err("product.code is missing or differs from the address")
    title = text_of(value_at(product, "name"))
    if title is None:
        return Err("product.name is missing")
    seller = _seller(product)
    if isinstance(seller, Err):
        return seller
    condition = _condition(product, structured, title, own_text, sold_by_kabum=seller.value == _KABUM_SELLER)
    if isinstance(condition, Err):
        return condition
    out_of_stock = _is_out_of_stock(product, structured, own_text)
    if isinstance(out_of_stock, Err):
        return out_of_stock
    regular = ShownPrice("product.price", price_of(value_at(product, "price")))
    pix = ShownPrice("product.priceWithDiscount", price_of(value_at(product, "priceWithDiscount")))
    prices = prices_of(regular, pix, own_text, _MEMBER_PROGRAMME)
    if isinstance(prices, Err):
        return prices
    if not out_of_stock.value and prices.value.card is None and prices.value.pix is None:
        return Err("product.price is missing from an available product")
    try:
        return Ok(
            ObservedListing(
                source_id=KABUM_ID,
                external_id=address.external_id,
                seller=seller.value,
                url=address.url,
                title=title,
                condition=condition.value,
                card_price=prices.value.card,
                pix_price=prices.value.pix,
                stock=0 if out_of_stock.value else None,
                seen_at=page.loaded_at,
                per_customer_limit=limit_per_customer(own_text),
                identifiers=structured_identifiers(structured).or_else(labelled_identifiers(own_text)),
            )
        )
    except ValueError:  # its message can quote the page
        return Err("the product data does not make a valid listing")


def _seller(product: object) -> Result[Seller, str]:
    is_marketplace = value_at(product, "flags", "isMarketplace")
    name = text_of(value_at(product, "sellerName"))
    if not isinstance(is_marketplace, bool):
        return Err("product.flags.isMarketplace is missing")
    if not is_marketplace:
        if name is not None and "kabum" not in name.lower():
            return Err("product.sellerName contradicts product.flags.isMarketplace")
        return Ok(_KABUM_SELLER)
    seller_id = identifier_of(value_at(product, "sellerId"))
    if seller_id is None:
        return Err("product.sellerId is missing from a marketplace product")
    if name is None:
        return Err("product.sellerName is missing from a marketplace product")
    return Ok(Seller(seller_id, name))


def _condition(
    product: object, structured: object, title: str, own_text: tuple[str, ...], *, sold_by_kabum: bool
) -> Result[Condition, str]:
    is_open_box = value_at(product, "flags", "isOpenbox")
    if not isinstance(is_open_box, bool):
        return Err("product.flags.isOpenbox is missing")
    undeclared = Condition.NEW if sold_by_kabum else Condition.UNKNOWN
    return Ok(condition_of(title, own_text, structured, is_open_box=is_open_box, undeclared=undeclared))


def _is_out_of_stock(product: object, structured: object, own_text: tuple[str, ...]) -> Result[bool, str]:
    """Any sign of being out of stock wins over the others."""
    is_available = value_at(product, "available")
    if (
        is_available is False
        or is_declared_out_of_stock(structured)
        or any(_SOLD_OUT.fullmatch(block) for block in own_text)
    ):
        return Ok(True)
    return Ok(False) if is_available is True else Err("product.available is missing")


def _is_another_product(href: str, address: ProductAddress) -> bool:
    target = product_address_of(href, address.url)
    return target is not None and target.external_id != address.external_id
