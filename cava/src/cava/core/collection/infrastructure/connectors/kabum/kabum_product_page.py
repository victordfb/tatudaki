import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from itertools import pairwise
from urllib.parse import urljoin, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.shared_kernel.money import Money, parse_brl
from cava.core.shared_kernel.result import Err, Ok, Result

KABUM_ID = SourceId("kabum")

_KABUM_SELLER = Seller(KABUM_ID.value, "KaBuM!")
_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_PRODUCT_PATH = re.compile(r"/produto/(?P<id>[0-9]+)(?:/[^/\s\ud800-\udfff]*)?/?")
_LONE_SURROGATE = re.compile(r"[\ud800-\udfff]")  # half an emoji in the JSON: cannot be encoded, so not stored
_PRICE_CEILING = Decimal(1_000_000_000)  # far above any product: a larger number is damaged data

_NOT_THE_PRODUCT_TAGS = frozenset({"header", "footer", "nav"})
_STRUCK_OUT_TAGS = frozenset({"del", "s", "strike"})

_NOT_FOUND = re.compile(r"\W*(?:ops\W+)?produto não encontrado\b", re.IGNORECASE)
_SOLD_OUT = re.compile(r"(?:produto )?esgotado[.!]?", re.IGNORECASE)
_BELOW_THE_CEILING = r"(?:[0-9]{1,3}(?:\.[0-9]{3}){1,2}|[0-9]{1,9})"  # reais, up to 999.999.999
_SINGLE_PAYMENT = re.compile(
    rf"(?<![0-9.,])1 ?x (?:de )?(?P<price>R\$ ?{_BELOW_THE_CEILING}(?:,[0-9]{{2}})?)(?![0-9]|[.,][0-9])", re.IGNORECASE
)
_MEMBER_PROGRAMME = re.compile(r"\bprime\b", re.IGNORECASE)
_LIMIT_PER_CUSTOMER = re.compile(
    r"\blimite de (?P<limit>[0-9]{1,6}) ?(?:unidades?|unidade\(s\))? ?por (?:cpf|cliente)\b", re.IGNORECASE
)

_REFURBISHED = r"(?:recondicionad[oa]s?|refurbished)\b"
_USED = r"(?:open[ -]?box|usad[oa]s?|seminov[oa]s?)\b"
_CONDITION_MARKS = ((_REFURBISHED, Condition.REFURBISHED), (_USED, Condition.USED))
_MARK_PREFIX = r"(?:(?:produto|item|condição) ?:? ?)?"
_LONGEST_MARK = 60  # characters; a longer block is a description, where "usado" can mean anything

_DECLARED_CONDITIONS = {
    "newcondition": Condition.NEW,
    "usedcondition": Condition.USED,
    "damagedcondition": Condition.USED,
    "refurbishedcondition": Condition.REFURBISHED,
}
_OUT_OF_STOCK_AVAILABILITIES = frozenset({"outofstock", "soldout", "discontinued"})

_LABEL_ALONE = re.compile(r"(?:EAN|GTIN|Part Number|MPN|Modelo) ?:?", re.IGNORECASE)
_GTIN_LABEL = re.compile(r"\W*(?:EAN|GTIN) ?: ?(?P<code>[0-9]{8,14})\b", re.IGNORECASE)
_MPN_LABEL = re.compile(r"\W*(?:Part Number|MPN) ?: ?(?P<code>\S{1,60})(?!\S)", re.IGNORECASE)
_MODEL_LABEL = re.compile(r"\W*Modelo ?: ?(?P<code>\S.{0,99})$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class ProductAddress:
    host: str
    external_id: str
    url: str  # without query string and fragment


@dataclass(frozen=True, slots=True)
class _Prices:
    card: Money | None
    pix: Money | None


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
    own_text = _text_of_the_product(document, address)
    product = _at(_json(document.script_by_id("__NEXT_DATA__")), "props", "pageProps", "product")
    if not isinstance(product, dict):
        if any(_NOT_FOUND.match(block) for block in own_text):
            return Ok(ListingGone())
        return Err("props.pageProps.product is missing from __NEXT_DATA__")
    return _read_product(product, _structured_product(document), own_text, address, page)


def _read_product(
    product: object, structured: object, own_text: tuple[str, ...], address: ProductAddress, page: LoadedPage
) -> Result[ObservedListing, str]:
    if _identifier(_at(product, "code")) != address.external_id:
        return Err("product.code is missing or differs from the address")
    title = _text(_at(product, "name"))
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
    prices = _prices(product, own_text)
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
                per_customer_limit=_limit_per_customer(own_text),
                identifiers=_identifiers(structured, own_text),
            )
        )
    except ValueError:  # its message can quote the page
        return Err("the product data does not make a valid listing")


def _seller(product: object) -> Result[Seller, str]:
    is_marketplace = _at(product, "flags", "isMarketplace")
    name = _text(_at(product, "sellerName"))
    if not isinstance(is_marketplace, bool):
        return Err("product.flags.isMarketplace is missing")
    if not is_marketplace:
        if name is not None and "kabum" not in name.lower():
            return Err("product.sellerName contradicts product.flags.isMarketplace")
        return Ok(_KABUM_SELLER)
    seller_id = _identifier(_at(product, "sellerId"))
    if seller_id is None:
        return Err("product.sellerId is missing from a marketplace product")
    if name is None:
        return Err("product.sellerName is missing from a marketplace product")
    return Ok(Seller(seller_id, name))


def _condition(
    product: object, structured: object, title: str, own_text: tuple[str, ...], *, sold_by_kabum: bool
) -> Result[Condition, str]:
    is_open_box = _at(product, "flags", "isOpenbox")
    if not isinstance(is_open_box, bool):
        return Err("product.flags.isOpenbox is missing")
    short_blocks = [block for block in own_text if len(block) <= _LONGEST_MARK]
    for mark, condition in _CONDITION_MARKS:
        in_title = re.search(rf"\b{mark}", title, re.IGNORECASE)
        if in_title or any(re.match(_MARK_PREFIX + mark, block, re.IGNORECASE) for block in short_blocks):
            return Ok(condition)
    if is_open_box:
        return Ok(Condition.USED)
    declared = _schema_term(_at(_first_offer(structured), "itemCondition"))
    if declared is not None:
        return Ok(_DECLARED_CONDITIONS.get(declared, Condition.UNKNOWN))
    return Ok(Condition.NEW if sold_by_kabum else Condition.UNKNOWN)


def _is_out_of_stock(product: object, structured: object, own_text: tuple[str, ...]) -> Result[bool, str]:
    """Any sign of being out of stock wins over the others."""
    is_available = _at(product, "available")
    if (
        is_available is False
        or _schema_term(_at(_first_offer(structured), "availability")) in _OUT_OF_STOCK_AVAILABILITIES
        or any(_SOLD_OUT.fullmatch(block) for block in own_text)
    ):
        return Ok(True)
    return Ok(False) if is_available is True else Err("product.available is missing")


def _prices(product: object, own_text: tuple[str, ...]) -> Result[_Prices, str]:
    regular, pix = _price(_at(product, "price")), _price(_at(product, "priceWithDiscount"))
    if regular is not None and pix is not None and pix > regular:
        return Err("product.priceWithDiscount is above product.price")
    single_payments = _single_payment_prices(own_text)
    if len(single_payments) > 1:
        return Err("the page shows different 1x prices")
    if not single_payments:
        return Ok(_Prices(regular, pix))
    single_payment = single_payments.pop()
    if regular is not None and single_payment > regular:
        return Err("the 1x price is above product.price")
    if pix is not None and single_payment < pix:  # such as the price of a warranty
        return Err("the 1x price is below product.priceWithDiscount")
    return Ok(_Prices(single_payment, pix))


def _single_payment_prices(own_text: tuple[str, ...]) -> set[Money]:
    parsed_prices = (
        parse_brl(match["price"])
        for block in own_text
        if _MEMBER_PROGRAMME.search(block) is None
        for match in _SINGLE_PAYMENT.finditer(block)
    )
    return {price.value for price in parsed_prices if isinstance(price, Ok)}


def _limit_per_customer(own_text: tuple[str, ...]) -> int | None:
    limits = (int(match["limit"]) for block in own_text for match in _LIMIT_PER_CUSTOMER.finditer(block))
    return min(limits, default=None)


def _identifiers(structured: object, own_text: tuple[str, ...]) -> ListingIdentifiers:
    brand = _at(structured, "brand")
    labels = tuple(_labelled_values(own_text))
    return ListingIdentifiers(
        gtin=_text(_at(structured, "gtin13")) or _text(_at(structured, "gtin")) or _labelled(_GTIN_LABEL, labels),
        brand=_text(brand) or _text(_at(brand, "name")),
        model=_labelled(_MODEL_LABEL, labels),
        mpn=_text(_at(structured, "mpn")) or _labelled(_MPN_LABEL, labels),
    )


def _labelled_values(own_text: tuple[str, ...]) -> Iterator[str]:
    """Every block, with a label that stands alone joined to the block after it, as in a table."""
    for block, following in pairwise((*own_text, "")):
        yield f"{block.rstrip(' :')}: {following}" if _LABEL_ALONE.fullmatch(block) else block


def _labelled(label: re.Pattern[str], blocks: tuple[str, ...]) -> str | None:
    return next((_text(match["code"]) for block in blocks if (match := label.match(block))), None)


def _text_of_the_product(document: HtmlDocument, address: ProductAddress) -> tuple[str, ...]:
    def is_about_something_else(element: HtmlElement) -> bool:
        if element.tag in _NOT_THE_PRODUCT_TAGS or element.tag in _STRUCK_OUT_TAGS:
            return True
        if element.tag != "a":
            return False
        target = product_address_of(element.attributes.get("href", ""), address.url)
        return target is not None and target.external_id != address.external_id

    return document.main.text_blocks(excluding=is_about_something_else)


def _structured_product(document: HtmlDocument) -> object:
    """The first JSON-LD `Product`, or None; a damaged block does not hide the others."""
    for script in document.scripts_of_type("application/ld+json"):
        content = _json(script)
        for entry in content if isinstance(content, list) else [content]:
            graph = _at(entry, "@graph")
            for candidate in [entry, *(graph if isinstance(graph, list) else [])]:
                types = _at(candidate, "@type")
                if types == "Product" or (isinstance(types, list) and "Product" in types):
                    return candidate
    return None


def _first_offer(structured: object) -> object:
    offers = _at(structured, "offers")
    if isinstance(offers, list):
        return offers[0] if offers else None
    return offers


def _json(text: str | None) -> object:
    """None for anything that is not valid JSON; numbers with decimals are exact."""
    if text is None:
        return None
    try:
        content: object = json.loads(text, parse_float=Decimal, parse_constant=lambda _: None)
    except ValueError, InvalidOperation, RecursionError:
        return None
    return content


def _at(data: object, *path: str) -> object:
    """The value under these keys, or None when one is missing or its parent is not an object."""
    for key in path:
        if not isinstance(data, dict):
            return None
        data = data.get(key)
    return data


def _text(value: object) -> str | None:
    """None also for damaged text, so that it is handled like a missing value."""
    if not isinstance(value, str) or _LONE_SURROGATE.search(value):
        return None
    return " ".join(value.split()) or None


def _identifier(value: object) -> str | None:
    """Ids come as numbers or as text."""
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return _text(value)


def _price(value: object) -> Money | None:
    if isinstance(value, bool) or not isinstance(value, int | Decimal):
        return None
    amount = Decimal(value)
    if not 0 < amount < _PRICE_CEILING:
        return None
    price = Money.rounded_half_up(amount)
    return price if price.is_positive() else None


def _schema_term(value: object) -> str | None:
    """`newcondition` for "https://schema.org/NewCondition", with or without the address."""
    text = _text(value)
    return None if text is None else text.rstrip("/").rpartition("/")[2].lower()
