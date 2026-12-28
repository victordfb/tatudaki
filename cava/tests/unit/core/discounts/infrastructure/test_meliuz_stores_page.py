from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.discounts.application.ports.cashback_providers import CashbackFetchFailureKind, PortalRate
from cava.core.discounts.infrastructure.providers.meliuz.meliuz_stores_page import (
    failure_of,
    parse_percent,
    parse_stores_page,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import changed

PAGE = (Path(__file__).parents[4] / "fixtures" / "meliuz" / "meliuz_stores.html").read_text(encoding="utf-8")
URL = "https://portal.example/lojas"


def loaded(html: str) -> LoadedPage:
    return LoadedPage(URL, URL, 200, html, datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE))


def store(name: str, rate: str) -> str:
    return f'<li class="store"><span class="store-name">{name}</span><span class="store-rate">{rate}</span></li>'


def page_of(*stores: str) -> str:
    return f"<html><body><main><ul>{''.join(stores)}</ul></main></body></html>"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("3%", Decimal("3")),
        ("2,5%", Decimal("2.5")),
        ("até 3%", Decimal("3")),
        ("Até 3%", Decimal("3")),
        ("até 2,25%", Decimal("2.25")),
        (" 3 % ", Decimal("3")),
        ("3\u00a0%", Decimal("3")),
        ("até\u00a04%", Decimal("4")),
        ("0,5%", Decimal("0.5")),
        ("12%", Decimal("12")),
    ],
)
def test_percent_texts_that_can_be_read(text: str, expected: Decimal) -> None:
    assert parse_percent(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "em breve",
        "3",
        "R$ 5",
        "R$ 5,00%",
        "3% a 5%",
        "3-5%",
        "de 2% até 4%",
        "até",
        "%",
        "3%%",
        "-3%",
        "1.000%",
        "até R$ 10",
        "2,555%",
    ],
)
def test_percent_texts_that_cannot_be_read_are_none(text: str) -> None:
    assert parse_percent(text) is None


def test_the_hand_built_page_lists_every_store_with_its_rate() -> None:
    result = parse_stores_page(loaded(PAGE))

    assert result == Ok(
        (
            PortalRate("Kabum", Decimal("3")),
            PortalRate("Pichau", Decimal("2.5")),
            PortalRate("Loja Desconhecida", Decimal("5")),
            PortalRate("Terabyte", None, text_ok=False),
        )
    )


def test_a_variant_of_the_page_changes_only_that_rate() -> None:
    result = parse_stores_page(
        loaded(changed(PAGE, '<span class="store-rate">3%</span>', '<span class="store-rate">4%</span>'))
    )

    assert isinstance(result, Ok)
    assert result.value[0] == PortalRate("Kabum", Decimal("4"))


def test_a_store_listed_twice_is_returned_twice_for_the_use_case_to_decide() -> None:
    result = parse_stores_page(loaded(page_of(store("Kabum", "3%"), store("Kabum", "4%"))))

    assert result == Ok((PortalRate("Kabum", Decimal("3")), PortalRate("Kabum", Decimal("4"))))


@pytest.mark.parametrize("rate", ["R$ 5", "3% a 5%", "sem cashback", ""])
def test_an_entry_with_a_range_a_currency_or_no_number_is_unreadable(rate: str) -> None:
    result = parse_stores_page(loaded(page_of(store("Kabum", rate))))

    assert result == Ok((PortalRate("Kabum", None, text_ok=False),))


def test_an_entry_without_a_rate_element_is_unreadable() -> None:
    html = page_of('<li class="store"><span class="store-name">Kabum</span></li>')

    assert parse_stores_page(loaded(html)) == Ok((PortalRate("Kabum", None, text_ok=False),))


def test_an_entry_without_a_name_has_a_blank_name() -> None:
    html = page_of('<li class="store"><span class="store-rate">3%</span></li>')

    result = parse_stores_page(loaded(html))

    assert isinstance(result, Ok)
    [entry] = result.value
    assert entry.store_name.strip() == ""


@pytest.mark.parametrize(
    "html",
    [
        "",
        "<html><body><main><p>Nada aqui</p></main></body></html>",
        "<div class='loja'><b>Kabum</b> 3%</div>",
        "not html at all <<<",
    ],
)
def test_a_page_that_does_not_match_the_layout_is_unreadable(html: str) -> None:
    result = parse_stores_page(loaded(html))

    assert isinstance(result, Err)
    assert result.error.kind is CashbackFetchFailureKind.UNREADABLE
    assert "<" not in result.error.detail
    assert html.strip()[:20] not in result.error.detail or html == ""


def test_a_class_that_only_contains_the_word_store_is_not_a_store() -> None:
    html = '<main><div class="store-list"><span class="store-name">Kabum</span></div></main>'

    result = parse_stores_page(loaded(html))

    assert isinstance(result, Err)


def test_the_connector_failure_kinds_map_one_to_one() -> None:
    for kind in FailureKind:
        mapped = failure_of(ConnectorFailure(kind, "detail"))
        assert mapped.kind.value == kind.value
        assert mapped.detail == "detail"
