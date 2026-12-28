from datetime import datetime
from decimal import Decimal
from pathlib import Path

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.discounts.application.ports.cashback_providers import CashbackFetchFailureKind, PortalRate
from cava.core.discounts.infrastructure.providers.meliuz.meliuz_cashback_provider import (
    MELIUZ,
    STORES_URL,
    MeliuzCashbackProvider,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import SavedPages

PAGE = (Path(__file__).parents[4] / "fixtures" / "meliuz" / "meliuz_stores.html").read_text(encoding="utf-8")


def test_it_reads_the_store_list_page_through_the_page_reader_only() -> None:
    pages = SavedPages(datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE))
    pages.serve(STORES_URL, PAGE)

    result = MeliuzCashbackProvider(pages).fetch()

    assert pages.reads == [STORES_URL]
    assert result == Ok(
        (
            PortalRate("Kabum", Decimal("3")),
            PortalRate("Pichau", Decimal("2.5")),
            PortalRate("Loja Desconhecida", Decimal("5")),
            PortalRate("Terabyte", None, text_ok=False),
        )
    )


def test_the_portal_is_named_meliuz_and_reads_an_https_address() -> None:
    assert MELIUZ == "Méliuz"
    assert STORES_URL.startswith("https://")


def test_a_failed_read_becomes_a_failure_of_the_same_kind_with_no_page_content() -> None:
    for kind in FailureKind:
        pages = SavedPages()
        pages.fail(STORES_URL, ConnectorFailure(kind, f"{STORES_URL} could not be read"))

        result = MeliuzCashbackProvider(pages).fetch()

        assert isinstance(result, Err)
        assert result.error.kind.value == kind.value
        assert result.error.detail == f"{STORES_URL} could not be read"


def test_a_page_with_no_store_list_is_unreadable() -> None:
    pages = SavedPages()
    pages.serve(STORES_URL, "<html><body><main><h1>Manutenção</h1></main></body></html>")

    result = MeliuzCashbackProvider(pages).fetch()

    assert isinstance(result, Err)
    assert result.error.kind is CashbackFetchFailureKind.UNREADABLE
