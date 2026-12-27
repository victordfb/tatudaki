import re
from dataclasses import dataclass
from http import HTTPStatus
from urllib.parse import urljoin, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.embedded_data import (
    first_offer_of,
    identifier_of,
    parse_json,
    price_of,
    structured_product_of,
    text_of,
    value_at,
)
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument
from cava.core.collection.infrastructure.connectors.product_page_rules import (
    PagePrices,
    ShownPrice,
    condition_of,
    is_declared_out_of_stock,
    labelled_identifiers,
    limit_per_customer,
    prices_of,
    structured_identifiers,
    text_of_the_product,
    with_labels_joined,
)
from cava.core.shared_kernel.result import Err, Ok, Result

PICHAU_ID = SourceId("pichau")

_PICHAU_SELLER = Seller(PICHAU_ID.value, "Pichau")
_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_PRODUCT_PATH = re.compile(r"/(?P<slug>[A-Za-z0-9._-]+)/?")

_NOT_FOUND = re.compile(r"\W*(?:ops\W+)?produto não encontrado\b", re.IGNORECASE)
_SOLD_OUT = re.compile(r"(?:produto )?(?:esgotado|indisponível)[.!]?", re.IGNORECASE)
_MEMBER_PROGRAMME = re.compile(r"\b(?:clube|assinantes?|membros?|vip)\b", re.IGNORECASE)

_SOLD_BY = r"\bvendido(?: e \w+)? por\b"
_ENDS_WITH_SOLD_BY = re.compile(rf".*{_SOLD_BY} ?:?", re.IGNORECASE)
_SOLD_BY_ANOTHER = re.compile(rf"{_SOLD_BY}(?! ?:? ?pichau\b)", re.IGNORECASE)
_PICHAU_NAME = re.compile(r"pichau\b", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ProductAddress:
    """An address with the shape of a product's; a category has the same shape."""

    host: str
    slug: str
    url: str  # without query string and fragment


def product_address_of(url: str, base_url: str = "") -> ProductAddress | None:
    try:
        parts = urlsplit(urljoin(base_url, url.strip()))
    except ValueError:  # such as an unclosed "[" in the host
        return None
    path = _PRODUCT_PATH.fullmatch(parts.path)
    if path is None or parts.scheme not in ("http", "https"):
        return None
    return ProductAddress(parts.netloc.lower(), path["slug"], f"{parts.scheme}://{parts.netloc}{parts.path}")


def parse_product_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    """Reads the data embedded in the page. Missing or contradictory data is a failure, never a guess."""
    return _read_page(page).map_err(
        lambda problem: ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}")
    )


def _read_page(page: LoadedPage) -> Result[ObservedListing | ListingGone, str]:
    if page.status in _GONE_STATUSES:
        return Ok(ListingGone())
    requested, address = product_address_of(page.requested_url), product_address_of(page.final_url)
    if requested is None or address is None or requested.host != address.host:
        return Err("the address did not lead to a product page")
    document = HtmlDocument.parse(page.html)
    own_text = text_of_the_product(document, lambda href: _is_another_page(href, address))
    product = value_at(parse_json(document.script_by_id("__NEXT_DATA__")), "props", "pageProps", "product")
    if not isinstance(product, dict):
        was_redirected = requested.slug != address.slug
        if not was_redirected and any(_NOT_FOUND.match(block) for block in own_text):
            return Ok(ListingGone())
        return Err("props.pageProps.product is missing from __NEXT_DATA__")
    return _read_product(product, structured_product_of(document), own_text, address, page)


def _read_product(
    product: object, structured: object, own_text: tuple[str, ...], address: ProductAddress, page: LoadedPage
) -> Result[ObservedListing, str]:
    # The SKU and not the address, which changes when the product is renamed.
    sku = identifier_of(value_at(product, "sku"))
    if sku is None:
        return Err("product.sku is missing")
    if identifier_of(value_at(product, "url_key")) not in (None, address.slug):
        return Err("product.url_key differs from the address")
    title = text_of(value_at(product, "name"))
    if title is None:
        return Err("product.name is missing")
    seller = _seller(structured, own_text)
    if isinstance(seller, Err):
        return seller
    is_open_box = _is_open_box(product)
    if isinstance(is_open_box, Err):
        return is_open_box
    out_of_stock = _is_out_of_stock(product, structured, own_text)
    if isinstance(out_of_stock, Err):
        return out_of_stock
    prices = _prices(product, own_text)
    if isinstance(prices, Err):
        return prices
    if not out_of_stock.value and prices.value.card is None and prices.value.pix is None:
        return Err("product.pichau_prices.final_price is missing from an available product")
    try:
        return Ok(
            ObservedListing(
                source_id=PICHAU_ID,
                external_id=sku,
                seller=seller.value,
                url=address.url,
                title=title,
                condition=condition_of(
                    title, own_text, structured, is_open_box=is_open_box.value, undeclared=Condition.NEW
                ),
                card_price=prices.value.card,
                pix_price=prices.value.pix,
                stock=0 if out_of_stock.value else None,
                seen_at=page.loaded_at,
                per_customer_limit=limit_per_customer(own_text),
                identifiers=_identifiers(product, structured, own_text),
            )
        )
    except ValueError:  # its message can quote the page
        return Err("the product data does not make a valid listing")


def _seller(structured: object, own_text: tuple[str, ...]) -> Result[Seller, str]:
    """Always Pichau: the price of a page that names another seller must not be stored as Pichau's."""
    seller = value_at(first_offer_of(structured), "seller")
    declared = value_at(seller, "name") if isinstance(seller, dict) else seller
    if declared is not None and _PICHAU_NAME.match(text_of(declared) or "") is None:  # unreadable is not Pichau either
        return Err("offers.seller in the JSON-LD is not Pichau")
    if any(_SOLD_BY_ANOTHER.search(block) for block in with_labels_joined(own_text, _ENDS_WITH_SOLD_BY)):
        return Err('the "Vendido por" text does not name Pichau')
    return Ok(_PICHAU_SELLER)


def _is_open_box(product: object) -> Result[bool, str]:
    flag = value_at(product, "openbox")
    if isinstance(flag, int) and flag in (0, 1):  # a bool is an int too
        return Ok(bool(flag))
    return Err("product.openbox is missing or is not a flag")


def _is_out_of_stock(product: object, structured: object, own_text: tuple[str, ...]) -> Result[bool, str]:
    """Any sign of being out of stock wins over the others."""
    status = value_at(product, "stock_status")
    if (
        status == "OUT_OF_STOCK"
        or is_declared_out_of_stock(structured)
        or any(_SOLD_OUT.fullmatch(block) for block in own_text)
    ):
        return Ok(True)
    return Ok(False) if status == "IN_STOCK" else Err("product.stock_status is missing or unknown")


def _prices(product: object, own_text: tuple[str, ...]) -> Result[PagePrices, str]:
    regular = price_of(value_at(product, "pichau_prices", "final_price"))
    in_full = price_of(value_at(product, "pichau_prices", "avista"))
    method = text_of(value_at(product, "pichau_prices", "avista_method"))
    if in_full is not None and method is None:
        return Err("product.pichau_prices.avista_method is missing")
    pix = in_full if method is not None and method.lower() == "pix" else None
    return prices_of(
        ShownPrice("product.pichau_prices.final_price", regular),
        ShownPrice("product.pichau_prices.avista", pix),
        own_text,
        _MEMBER_PROGRAMME,
    )


def _identifiers(product: object, structured: object, own_text: tuple[str, ...]) -> ListingIdentifiers:
    """The SKU is not used as the MPN, even when they look alike: products are linked by brand and MPN."""
    embedded = ListingIdentifiers(
        gtin=identifier_of(value_at(product, "codigo_barra")), brand=text_of(value_at(product, "marcas_info", "name"))
    )
    return structured_identifiers(structured).or_else(embedded).or_else(labelled_identifiers(own_text))


def _is_another_page(href: str, address: ProductAddress) -> bool:
    target = product_address_of(href, address.url)
    return target is not None and target.host == address.host and target.slug != address.slug
