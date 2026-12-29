import re
from http import HTTPStatus
from urllib.parse import urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.listing_details import Condition, ListingIdentifiers, Seller
from cava.core.collection.domain.observation import ListingGone, ObservedListing
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.embedded_data import text_of
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.collection.infrastructure.connectors.magazine_luiza.magazine_luiza_addresses import (
    ProductAddress,
    is_another_product,
    product_address_of,
)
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

MAGAZINE_LUIZA_ID = SourceId("magazine-luiza")

_MAGAZINE_LUIZA = Seller(MAGAZINE_LUIZA_ID.value, "Magazine Luiza")
_OWN_STORE_SLUGS = frozenset({"magazineluiza", "magalu"})
_GONE_STATUSES = frozenset({HTTPStatus.NOT_FOUND, HTTPStatus.GONE})
_STRUCK_OUT_TAGS = frozenset({"del", "s", "strike"})
_INLINE_TAGS = frozenset({"a", "b", "em", "i", "small", "span", "strong"})

_NOT_FOUND = re.compile(r"página não encontrada|produto não encontrado|não encontramos esta página", re.IGNORECASE)
_MEMBER_PROGRAMME = re.compile(
    r"\b(?:clube magalu|clube da lu|magalu vantagens|magalu plus|cartão magalu)\b"
    r"|\b(?:assinantes?|assinatura|para membros|membro)\b",
    re.IGNORECASE,
)
_AMOUNT = re.compile(BRL_AMOUNT)
_PAID_BY_PIX = re.compile(rf"(?P<price>{BRL_AMOUNT}) (?:[àa] vista )?no pix\b", re.IGNORECASE)

_OUT_OF_STOCK = re.compile(r"\b(?:produto indispon[ií]vel|indispon[ií]vel|esgotado|avise-me)\b", re.IGNORECASE)
_BUY_BUTTON = re.compile(r"adicionar à sacola|comprar(?: agora)?", re.IGNORECASE)

_STORE = r"(?:magalu|magazine luiza)"
_SOLD_BY_MAGAZINE_LUIZA = re.compile(
    rf"(?:vendido e entregue por|vendido por) {_STORE}(?: e entregue por {_STORE})?[.!]?", re.IGNORECASE
)
_SELLER_PATH = re.compile(r"/lojista/(?P<slug>[a-z0-9][a-z0-9_-]{0,80})/?", re.IGNORECASE)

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
    if requested.code != address.code:
        return Err("the address led to another product")
    document = HtmlDocument.parse(page.html)
    own_text = text_of_the_product(document, lambda href: is_another_product(href, address))
    if requested.url == address.url and _is_same_address(page) and any(_NOT_FOUND.search(b) for b in own_text):
        return Ok(ListingGone())
    return _read_product(list(document.main.descendants()), own_text, address, page, known_seller)


def _is_same_address(page: LoadedPage) -> bool:
    """A not-found text after a redirect to another path is not a gone product."""
    requested, final = urlsplit(page.requested_url), urlsplit(page.final_url)
    return requested.path.rstrip("/") == final.path.rstrip("/")


def _read_product(
    elements: list[HtmlElement],
    own_text: tuple[str, ...],
    address: ProductAddress,
    page: LoadedPage,
    known_seller: Seller | None,
) -> Result[ObservedListing, str]:
    title_element = _by_testid(elements, "heading-product-title")
    title = None if title_element is None else _text_of(title_element)
    if title is None:
        return Err("the product title is missing")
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
                source_id=MAGAZINE_LUIZA_ID,
                external_id=address.code,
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
    """Any sign of being out of stock wins; a quantity such as "Restam 3 unidades" is not used."""
    buy_box = _by_testid(elements, "mod-buybox")
    blocks = () if buy_box is None else buy_box.text_blocks()
    if _by_testid(elements, "out-of-stock") is not None or any(_OUT_OF_STOCK.search(block) for block in blocks):
        return Ok(0)
    if any(_BUY_BUTTON.fullmatch(block) for block in blocks):
        return Ok(None)
    return Err("the availability is missing or unknown")


def _seller(elements: list[HtmlElement], known_seller: Seller | None) -> Result[Seller, str]:
    info = _by_testid(elements, "seller-info")
    if info is None:
        return Err("no seller is shown") if known_seller is None else Ok(known_seller)
    link = next(
        (element for element in info.descendants() if element.attributes.get("data-testid") == "seller-link"), None
    )
    own_words = info.text_blocks(excluding=lambda element: element is link)
    sold_by_magazine_luiza = any(_SOLD_BY_MAGAZINE_LUIZA.fullmatch(block) for block in own_words)
    if link is not None and sold_by_magazine_luiza:
        return Err("the page names both Magazine Luiza and a third party as the seller")
    if link is not None:
        slug, name = _slug_of(link.attributes.get("href", "")), _text_of(link)
        if slug is None or name is None:
            return Err("the seller link has no readable id or name")
        return Ok(_MAGAZINE_LUIZA if slug in _OWN_STORE_SLUGS else Seller(slug, name))
    return Ok(_MAGAZINE_LUIZA) if sold_by_magazine_luiza else Err("the seller text names no seller")


def _slug_of(href: str) -> str | None:
    try:
        path = urlsplit(href).path
    except ValueError:
        return None
    found = _SELLER_PATH.fullmatch(path)
    return None if found is None else found["slug"].lower()


def _prices(elements: list[HtmlElement]) -> Result[PagePrices, str]:
    """Only the price block counts: its amounts are the card price and the PIX price, never computed.

    A part of the block that names a programme or a store card is not read (BR-COL-18).
    """
    block = _by_testid(elements, "mod-productprice")
    roots = [] if block is None else _parts_without_member_prices(block)
    own_text = tuple(text for root in roots for text in root.text_blocks(excluding=_is_old_price))
    card = _main_price(roots)
    pix = _pix_price(own_text)
    if isinstance(card, Err):
        return card
    if isinstance(pix, Err):
        return pix
    return prices_of(
        ShownPrice("the main price", card.value), ShownPrice("the PIX price", pix.value), own_text, _MEMBER_PROGRAMME
    )


def _parts_without_member_prices(block: HtmlElement) -> list[HtmlElement]:
    """A part that names a programme is dropped whole, unless it holds parts of its own that do not name it:
    the price and its "para membros" label are inline neighbours, so they go together."""
    roots: list[HtmlElement] = []
    pending = [block]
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
        if element.attributes.get("data-testid") == "price-value"
        for text in element.text_blocks()
        for match in _AMOUNT.finditer(text)
    }
    return _single_amount(amounts, "main")


def _pix_price(own_text: tuple[str, ...]) -> Result[Money | None, str]:
    return _single_amount({match["price"] for text in own_text for match in _PAID_BY_PIX.finditer(text)}, "PIX")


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
    return element.tag in _STRUCK_OUT_TAGS or element.attributes.get("data-testid") == "price-original"


def _condition(title: str, own_text: tuple[str, ...], seller: Seller) -> Condition:
    marked = condition_of(title, own_text, None, is_open_box=False, undeclared=Condition.UNKNOWN)
    if marked != Condition.UNKNOWN:
        return marked
    if any(_DECLARED_NEW.match(block) for block in with_labels_joined(own_text, _LABEL_ALONE)):
        return Condition.NEW
    return Condition.NEW if seller == _MAGAZINE_LUIZA else Condition.UNKNOWN


def _identifiers(own_text: tuple[str, ...]) -> ListingIdentifiers:
    """Codes come only from labelled rows of the product details; Magalu's own product code is not one."""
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


def _by_testid(elements: list[HtmlElement], testid: str) -> HtmlElement | None:
    return next((element for element in elements if element.attributes.get("data-testid") == testid), None)


def _text_of(element: HtmlElement) -> str | None:
    return text_of(" ".join(element.text_blocks()))
