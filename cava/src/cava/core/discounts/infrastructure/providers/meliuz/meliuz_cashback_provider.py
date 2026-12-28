from cava.core.collection.infrastructure.browser.page_reader import PageReader
from cava.core.discounts.application.ports.cashback_providers import CashbackFetchFailure, PortalRate
from cava.core.discounts.infrastructure.providers.meliuz.meliuz_stores_page import failure_of, parse_stores_page
from cava.core.shared_kernel.result import Err, Result

MELIUZ = "Méliuz"
# Not verified against the real site: no page was captured (Q39 D16); a wrong address fails safe.
STORES_URL = "https://www.meliuz.com.br/desconto"


class MeliuzCashbackProvider:
    """Reads Méliuz's store list through the polite page reader; it never opens a browser itself."""

    def __init__(self, reader: PageReader) -> None:
        self._reader = reader

    def fetch(self) -> Result[tuple[PortalRate, ...], CashbackFetchFailure]:
        page = self._reader.read(STORES_URL)
        if isinstance(page, Err):
            return Err(failure_of(page.error))
        return parse_stores_page(page.value)
