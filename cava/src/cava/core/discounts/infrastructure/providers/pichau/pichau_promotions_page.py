import re
from datetime import date
from decimal import Decimal, InvalidOperation
from http import HTTPStatus
from urllib.parse import urlsplit

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.discounts.application.ports.coupon_provider import (
    CouponsRead,
    ScrapedAmount,
    ScrapedCoupon,
    ScrapedDiscount,
    ScrapedFreeShipping,
    ScrapedPercent,
)
from cava.core.shared_kernel.result import Err, Ok, Result

HOST = "www.pichau.com.br"
PROMOTIONS_PATH = "/promocoes"
PROMOTIONS_URL = f"https://{HOST}{PROMOTIONS_PATH}"

_CARD = "coupon-card"
_CODE = "coupon-code"
_MONEY = r"(?P<{name}>\d{{1,3}}(?:\.\d{{3}})+(?:,\d{{2}})?|\d+(?:,\d{{2}})?)"
_PERCENT = re.compile(r"(?P<percent>\d+(?:[.,]\d+)?)\s*%")
_CAP = re.compile(r"\bat[eé]\s+R\$\s*" + _MONEY.format(name="cap"), re.IGNORECASE)
_AMOUNT = re.compile(r"R\$\s*" + _MONEY.format(name="amount") + r"\s+(?:de\s+)?(?:desconto|off)\b", re.IGNORECASE)
_MINIMUM = re.compile(
    r"\b(?:acima\s+de|a\s+partir\s+de|m[ií]nimo\s+de)\s+R\$\s*" + _MONEY.format(name="minimum"), re.IGNORECASE
)
_FREE_SHIPPING = re.compile(r"\bfrete\s+gr[aá]tis\b", re.IGNORECASE)
_EXPIRY = re.compile(r"\bv[aá]lido\s+at[eé]\s+(?P<day>\d{1,2})/(?P<month>\d{1,2})/(?P<year>\d{4})", re.IGNORECASE)
_SCOPE = re.compile(
    r"\bem\s+(?P<scope>[^.,;]*?)(?=\s+(?:acima|a\s+partir|v[aá]lid|com\b|para\b)|[.,;]|$)", re.IGNORECASE
)
_WHOLE_ORDER_SCOPES = frozenset(
    {
        "todo o site",
        "todo site",
        "toda a loja",
        "toda loja",
        "todas as compras",
        "todos os produtos",
        "compras",
        "pedidos",
        "todo o pedido",
        "todo o carrinho",
    }
)
_NO_COUPONS = re.compile(r"\bnenhum\s+cupom\s+dispon[ií]vel\b", re.IGNORECASE)


def parse_promotions_page(page: LoadedPage) -> Result[CouponsRead, ConnectorFailure]:
    """Reads the coupon cards. A card that cannot be read is skipped and counted; a page that is not the
    promotions page, or has neither cards nor the message that there are none, is a failure."""
    problem = _problem_of(page)
    if problem is not None:
        return Err(ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: {problem}"))
    main = HtmlDocument.parse(page.html).main
    cards = [element for element in main.descendants() if element.attributes.get("data-cy") == _CARD]
    if not cards:
        if any(_NO_COUPONS.search(block) for block in main.text_blocks()):
            return Ok(CouponsRead(()))
        return Err(ConnectorFailure(FailureKind.UNREADABLE, f"{page.requested_url}: no coupon cards on the page"))
    coupons: list[ScrapedCoupon] = []
    unreadable = 0
    for card in cards:
        coupon = _coupon_of(card)
        if coupon is None:
            unreadable += 1
        else:
            coupons.append(coupon)
    return Ok(CouponsRead(tuple(coupons), unreadable))


def _problem_of(page: LoadedPage) -> str | None:
    if page.status >= HTTPStatus.BAD_REQUEST:
        return f"the promotions page answered status {page.status}"
    address = urlsplit(page.final_url)
    if address.netloc.lower() != HOST or address.path.rstrip("/") != PROMOTIONS_PATH:
        return "the address led to another page"
    return None


def _coupon_of(card: HtmlElement) -> ScrapedCoupon | None:
    code_element = next((element for element in card.descendants() if element.attributes.get("data-cy") == _CODE), None)
    if code_element is None:
        return None
    code = " ".join(code_element.text_blocks())
    if not code:
        return None
    terms = " ".join(card.text_blocks(excluding=lambda element: element is code_element))
    discount = _discount_of(terms)
    if discount is None:
        return None
    minimum = _MINIMUM.search(terms)
    expiry = _EXPIRY.search(terms)
    expires_on = None
    if expiry is not None:
        try:
            expires_on = date(int(expiry["year"]), int(expiry["month"]), int(expiry["day"]))
        except ValueError:
            return None
    return ScrapedCoupon(
        code=code,
        discount=discount,
        terms=terms,
        minimum_amount=None if minimum is None else _money(minimum["minimum"]),
        scoped=_is_scoped(terms),
        expires_on=expires_on,
    )


def _discount_of(terms: str) -> ScrapedDiscount | None:
    try:
        percent = _PERCENT.search(terms)
        if percent is not None:
            cap = _CAP.search(terms)
            return ScrapedPercent(
                Decimal(percent["percent"].replace(",", ".")), None if cap is None else _money(cap["cap"])
            )
        amount = _AMOUNT.search(terms)
        if amount is not None:
            return ScrapedAmount(_money(amount["amount"]))
    except InvalidOperation:
        return None
    return ScrapedFreeShipping() if _FREE_SHIPPING.search(terms) else None


def _is_scoped(terms: str) -> bool:
    scope = _SCOPE.search(terms)
    return scope is not None and " ".join(scope["scope"].lower().split()) not in _WHOLE_ORDER_SCOPES


def _money(text: str) -> Decimal:
    return Decimal(text.replace(".", "").replace(",", "."))
