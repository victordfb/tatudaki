import re
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.amazon_br.amazon_br_addresses import (
    ProductAddress,
    is_another_product,
    product_address_of,
)
from cava.core.collection.infrastructure.connectors.embedded_data import text_of
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.collection.infrastructure.connectors.product_page_rules import (
    BRL_AMOUNT,
    PagePrices,
    ShownPrice,
    condition_of,
    limit_per_customer,
    prices_of,
    text_of_the_product,
    with_labels_joined,
)
from cava.core.shared_kernel.money import Money, parse_brl
from cava.core.shared_kernel.result import Err, Ok, Result

AMAZON_BR_ID = SourceId("amazon-br")

_AMAZON_SELLER = Seller(AMAZON_BR_ID.value, "Amazon")
_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_STRUCK_OUT_TAGS = frozenset({"del", "s", "strike"})
_INLINE_TAGS = frozenset({"a", "b", "em", "i", "small", "span", "strong"})

_NOT_FOUND = re.compile(r"não conseguimos encontrar esta página", re.IGNORECASE)
_MEMBER_PROGRAMME = re.compile(
    r"\b(?:prime|assine e economize|compra recorrente|recorrência|assinatura)\b", re.IGNORECASE
)
_AMOUNT = re.compile(BRL_AMOUNT)
_PAID_BY_PIX = re.compile(rf"(?P<price>{BRL_AMOUNT}) (?:[àa] vista )?no pix\b", re.IGNORECASE)

_OUT_OF_STOCK = re.compile(
    r"\b(?:indispon[ií]vel no momento|atualmente indispon[ií]vel|n[ãa]o dispon[ií]vel|produto indispon[ií]vel)\b",
    re.IGNORECASE,
)
_IN_STOCK = re.compile(r"em estoque[.!]?|resta(?:m)? apenas [0-9]{1,6} (?:unidades? )?em estoque[.!]?", re.IGNORECASE)

_SOLD_BY_AMAZON = re.compile(
    r"\b(?:vendido e entregue por|enviado e vendido por|vendido por) amazon(?: ?\.com\.br)?(?![\w-])(?! warehouse)",
    re.IGNORECASE,
)
_SELLER_ID = re.compile(r"[A-Z0-9]{8,20}")
_SELLER_LINK = "sellerProfileTriggerId"

_LABELS = (
    r"(?:EAN|GTIN|Código de barras|Número da peça|Part Number|MPN|Número do modelo(?: do item)?|Modelo|Marca|Condição)"
)
_LABEL_ALONE = re.compile(rf"{_LABELS} ?:?", re.IGNORECASE)
_AFTER_LABEL = r" ?: ?[\u200e\u200f ]*"
_GTIN_LABEL = re.compile(rf"\W*(?:EAN|GTIN|Código de barras){_AFTER_LABEL}(?P<code>[0-9]{{8,14}})\b", re.IGNORECASE)
_MPN_LABEL = re.compile(
    rf"\W*(?:Número da peça|Part Number|MPN){_AFTER_LABEL}(?P<code>\S{{1,60}})(?!\S)", re.IGNORECASE
)
_MODEL_LABEL = re.compile(
    rf"\W*(?:Número do modelo(?: do item)?|Modelo){_AFTER_LABEL}(?P<code>\S.{{0,99}})$", re.IGNORECASE
)
_BRAND_LABEL = re.compile(rf"\W*Marca{_AFTER_LABEL}(?P<code>\S.{{0,99}})$", re.IGNORECASE)
_NO_CODE = frozenset({"n/a", "na", "-", "nenhum"})
_DECLARED_NEW = re.compile(r"\W*Condição ?: ?novo\b", re.IGNORECASE)


def parse_product_page(
    page: LoadedPage, known_seller: Seller | None = None
) -> Result[ObservedListing | ListingGone, ConnectorFailure]:
    """Reads the visible page. Missing or contradictory data is a failure, never a guess.

    `known_seller` is the seller of the listing being refreshed: a sold-out page that names nobody keeps it.
    """
    return _read_page(page, known_seller).map_err(
        lambda problem: ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}")
    )


def _read_page(page: LoadedPage, known_seller: Seller | None) -> Result[ObservedListing | ListingGone, str]:
    if page.status in _GONE_STATUSES:
        return Ok(ListingGone())
    requested, address = product_address_of(page.requested_url), product_address_of(page.final_url)
    if requested is None or address is None:
        return Err("the address did not lead to a product page")
    if requested.asin != address.asin:
        return Err("the address led to another product")
    document = HtmlDocument.parse(page.html)
    own_text = text_of_the_product(document, lambda href: is_another_product(href, address))
    if requested.url == address.url and any(_NOT_FOUND.search(block) for block in own_text):
        return Ok(ListingGone())
    return _read_product(list(document.main.descendants()), own_text, address, page, known_seller)


def _read_product(
    elements: list[HtmlElement],
    own_text: tuple[str, ...],
    address: ProductAddress,
    page: LoadedPage,
    known_seller: Seller | None,
) -> Result[ObservedListing, str]:
    asin_field = _by_id(elements, "ASIN")
    if asin_field is not None and asin_field.attributes.get("value", "").strip() != address.asin:
        return Err("the ASIN on the page differs from the address")
    title_element = _by_id(elements, "productTitle")
    title = None if title_element is None else _text_of(title_element)
    if title is None:
        return Err("productTitle is missing")
    stock = _stock(elements)
    if isinstance(stock, Err):
        return stock
    is_out_of_stock = stock.value == 0
    seller = _seller(elements, known_seller if is_out_of_stock else None)
    if isinstance(seller, Err):
        return seller
    prices = _prices(elements)
    if isinstance(prices, Err):
        return prices
    if not is_out_of_stock and prices.value.card is None and prices.value.pix is None:
        return Err("the main price is missing from an available product")
    try:
        return Ok(
            ObservedListing(
                source_id=AMAZON_BR_ID,
                external_id=address.asin,
                seller=seller.value,
                url=address.url,
                title=title,
                condition=_condition(title, own_text, seller.value),
                card_price=prices.value.card,
                pix_price=prices.value.pix,
                stock=stock.value,
                seen_at=page.loaded_at,
                per_customer_limit=limit_per_customer(own_text),
                identifiers=_identifiers(own_text),
            )
        )
    except ValueError:  # its message can quote the page
        return Err("the product data does not make a valid listing")


def _stock(elements: list[HtmlElement]) -> Result[int | None, str]:
    """Any sign of being out of stock wins; the quantity of "Resta apenas 3" is not used."""
    availability = _by_id(elements, "availability")
    blocks = () if availability is None else availability.text_blocks()
    if _by_id(elements, "outOfStock") is not None or any(_OUT_OF_STOCK.search(block) for block in blocks):
        return Ok(0)
    if any(_IN_STOCK.fullmatch(block) for block in blocks):
        return Ok(None)
    return Err("the availability is missing or unknown")


def _seller(elements: list[HtmlElement], known_seller: Seller | None) -> Result[Seller, str]:
    merchant = _by_id(elements, "merchant-info")
    if merchant is None:
        return Err("no merchant is shown") if known_seller is None else Ok(known_seller)
    link = next((element for element in merchant.descendants() if element.attributes.get("id") == _SELLER_LINK), None)
    sold_by_amazon = _SOLD_BY_AMAZON.search(" ".join(merchant.text_blocks())) is not None
    if link is not None and sold_by_amazon:
        return Err("the page names both Amazon and a third party as the seller")
    if link is not None:
        seller_id, name = _seller_id_of(link.attributes.get("href", "")), _text_of(link)
        if seller_id is None or name is None:
            return Err("the seller link has no readable id or name")
        return Ok(Seller(seller_id, name))
    return Ok(_AMAZON_SELLER) if sold_by_amazon else Err("the merchant text names no seller")


def _seller_id_of(href: str) -> str | None:
    try:
        ids = parse_qs(urlsplit(href).query).get("seller", [])
    except ValueError:
        return None
    return ids[0] if len(ids) == 1 and _SELLER_ID.fullmatch(ids[0]) else None


def _prices(elements: list[HtmlElement]) -> Result[PagePrices, str]:
    """Only the price block counts: its amounts are the card price and the PIX price, never computed.

    A part of the block that names a member programme (Prime, subscribe and save) is not read (BR-COL-18).
    """
    core = _by_id(elements, "corePrice_feature_div")
    roots = [] if core is None else _parts_without_member_prices(core)
    own_text = tuple(block for root in roots for block in root.text_blocks(excluding=_is_old_price))
    card = _main_price(roots)
    pix = _pix_price(own_text)
    if isinstance(card, Err):
        return card
    if isinstance(pix, Err):
        return pix
    return prices_of(
        ShownPrice("the main price", card.value), ShownPrice("the PIX price", pix.value), own_text, _MEMBER_PROGRAMME
    )


def _parts_without_member_prices(core: HtmlElement) -> list[HtmlElement]:
    """A block that names a programme is dropped whole, unless it holds blocks of its own that do not name it:
    the price and its "para membros Prime" label are inline neighbours, so they go together."""
    roots: list[HtmlElement] = []
    pending = [core]
    while pending:
        element = pending.pop()
        if _is_old_price(element):
            continue
        if _MEMBER_PROGRAMME.search(" ".join(element.text_blocks())) is None:
            roots.append(element)
        else:
            pending.extend(
                child for child in element.children if isinstance(child, HtmlElement) and child.tag not in _INLINE_TAGS
            )
    return roots


def _main_price(roots: list[HtmlElement]) -> Result[Money | None, str]:
    amounts = {
        match.group()
        for root in roots
        for element in root.descendants(excluding=_is_old_price)
        if "priceToPay" in element.attributes.get("class", "").split()
        for block in element.text_blocks()
        for match in _AMOUNT.finditer(block)
    }
    return _single_amount(amounts, "main")


def _pix_price(own_text: tuple[str, ...]) -> Result[Money | None, str]:
    return _single_amount({match["price"] for block in own_text for match in _PAID_BY_PIX.finditer(block)}, "PIX")


def _single_amount(amounts: set[str], name: str) -> Result[Money | None, str]:
    prices: set[Money] = set()
    for amount in amounts:
        parsed = parse_brl(amount)
        if isinstance(parsed, Err):
            return Err(f"the {name} price cannot be read")
        prices.add(parsed.value)
    if len(prices) > 1:
        return Err(f"the page shows different {name} prices")
    return Ok(next(iter(prices), None))


def _is_old_price(element: HtmlElement) -> bool:
    return element.tag in _STRUCK_OUT_TAGS or "a-text-price" in element.attributes.get("class", "").split()


def _condition(title: str, own_text: tuple[str, ...], seller: Seller) -> Condition:
    marked = condition_of(title, own_text, None, is_open_box=False, undeclared=Condition.UNKNOWN)
    if marked != Condition.UNKNOWN:
        return marked
    if any(_DECLARED_NEW.match(block) for block in with_labels_joined(own_text, _LABEL_ALONE)):
        return Condition.NEW
    return Condition.NEW if seller == _AMAZON_SELLER else Condition.UNKNOWN


def _identifiers(own_text: tuple[str, ...]) -> ListingIdentifiers:
    """Codes come only from labelled rows of the product details; the ASIN is the page's own number, not a code."""
    blocks = with_labels_joined(own_text, _LABEL_ALONE)
    return ListingIdentifiers(
        gtin=_labelled(_GTIN_LABEL, blocks),
        brand=_labelled(_BRAND_LABEL, blocks),
        model=_labelled(_MODEL_LABEL, blocks),
        mpn=_labelled(_MPN_LABEL, blocks),
    )


def _labelled(label: re.Pattern[str], blocks: tuple[str, ...]) -> str | None:
    code = next((text_of(match["code"]) for block in blocks if (match := label.match(block))), None)
    return None if code is None or code.casefold() in _NO_CODE else code


def _by_id(elements: list[HtmlElement], element_id: str) -> HtmlElement | None:
    return next((element for element in elements if element.attributes.get("id") == element_id), None)


def _text_of(element: HtmlElement) -> str | None:
    return text_of(" ".join(element.text_blocks()))
