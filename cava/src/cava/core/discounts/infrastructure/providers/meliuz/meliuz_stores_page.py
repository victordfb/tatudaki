import re
from decimal import Decimal

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument, HtmlElement
from cava.core.discounts.application.ports.cashback_providers import (
    CashbackFetchFailure,
    CashbackFetchFailureKind,
    PortalRate,
)
from cava.core.shared_kernel.result import Err, Ok, Result

_STORE_CLASS = "store"
_NAME_CLASS = "store-name"
_RATE_CLASS = "store-rate"
_PERCENT = re.compile(r"^(?:até\s+)?(?P<number>\d{1,3}(?:,\d{1,2})?)\s*%$")


def parse_stores_page(page: LoadedPage) -> Result[tuple[PortalRate, ...], CashbackFetchFailure]:
    """Reads the hand-built layout of the store list: one `store` element per store, holding `store-name` and
    `store-rate`. The real page's markup is unverified (no capture was made), so a page that does not match fails
    as unreadable and nothing is stored."""
    main = HtmlDocument.parse(page.html).main
    stores = [element for element in main.descendants() if _has_class(element, _STORE_CLASS)]
    if not stores:
        return Err(CashbackFetchFailure(CashbackFetchFailureKind.UNREADABLE, "the page has no store list"))
    return Ok(tuple(_rate_of(store) for store in stores))


def parse_percent(text: str) -> Decimal | None:
    """ "3%", "2,5%" and "até 3%"; a range, a currency value or a text with no number is None."""
    normalized = " ".join(text.replace("\u00a0", " ").split()).casefold()
    matched = _PERCENT.fullmatch(normalized)
    return None if matched is None else Decimal(matched["number"].replace(",", "."))


def _rate_of(store: HtmlElement) -> PortalRate:
    name = _text_of(store, _NAME_CLASS)
    rate_text = _text_of(store, _RATE_CLASS)
    percent = None if rate_text is None else parse_percent(rate_text)
    return PortalRate(name or "", percent, text_ok=percent is not None)


def _text_of(store: HtmlElement, css_class: str) -> str | None:
    holder = next((element for element in store.descendants() if _has_class(element, css_class)), None)
    return None if holder is None else " ".join(holder.text_blocks()) or None


def _has_class(element: HtmlElement, css_class: str) -> bool:
    return css_class in element.attributes.get("class", "").split()


def failure_of(failure: ConnectorFailure) -> CashbackFetchFailure:
    return CashbackFetchFailure(CashbackFetchFailureKind(failure.kind.value), failure.detail)
