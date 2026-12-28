from datetime import date, datetime
from decimal import Decimal

import pytest

from cava.core.collection.domain.connector_failure import FailureKind
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.discounts.application.ports.coupon_provider import (
    CouponsRead,
    ScrapedAmount,
    ScrapedCoupon,
    ScrapedFreeShipping,
    ScrapedPercent,
)
from cava.core.discounts.infrastructure.providers.pichau.pichau_promotions_page import (
    PROMOTIONS_URL,
    parse_promotions_page,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from tests.conftest import pichau_promotions_page

LOADED_AT = datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)


def loaded(html: str, *, final_url: str = PROMOTIONS_URL, status: int = 200) -> LoadedPage:
    return LoadedPage(PROMOTIONS_URL, final_url, status, html, LOADED_AT)


def card(code: str, text: str) -> str:
    return f'<li data-cy="coupon-card"><strong data-cy="coupon-code">{code}</strong><p>{text}</p></li>'


def page_of(*cards: str) -> LoadedPage:
    html = pichau_promotions_page()
    start, end = html.index("<ul>") + len("<ul>"), html.index("</ul>")
    return loaded(html[:start] + "".join(cards) + html[end:])


def read_of(*cards: str) -> CouponsRead:
    result = parse_promotions_page(page_of(*cards))
    assert isinstance(result, Ok), result
    return result.value


def one_coupon(text: str, code: str = "TATU10") -> ScrapedCoupon:
    [coupon] = read_of(card(code, text)).coupons
    return coupon


def test_the_saved_page_gives_pich5_five_percent_limited_to_hardware() -> None:
    result = parse_promotions_page(loaded(pichau_promotions_page()))

    assert isinstance(result, Ok)
    assert result.value.unreadable == 0
    [coupon] = result.value.coupons
    assert coupon.code == "PICH5"
    assert coupon.discount == ScrapedPercent(Decimal(5), None)
    assert coupon.scoped is True
    assert (coupon.minimum_amount, coupon.expires_on, coupon.seller) == (None, None, None)
    assert "5% em hardware" in coupon.terms


def test_the_menu_and_footer_outside_the_main_content_are_not_coupons() -> None:
    result = parse_promotions_page(loaded(pichau_promotions_page()))

    assert isinstance(result, Ok)
    assert [coupon.code for coupon in result.value.coupons] == ["PICH5"]


def test_a_coupon_for_the_whole_site_is_not_scoped() -> None:
    coupon = one_coupon("10% em todo o site")

    assert coupon.discount == ScrapedPercent(Decimal(10), None)
    assert coupon.scoped is False


@pytest.mark.parametrize("text", ["10% de desconto", "10% em todas as compras", "10% em compras", "10% em todo o site"])
def test_a_card_with_no_scope_words_or_a_whole_order_scope_is_not_scoped(text: str) -> None:
    assert one_coupon(text).scoped is False


@pytest.mark.parametrize("text", ["10% em placas de vídeo", "10% em hardware", "15% em memórias"])
def test_any_other_text_after_em_is_a_scope(text: str) -> None:
    assert one_coupon(text).scoped is True


def test_a_percent_with_a_cap() -> None:
    coupon = one_coupon("10% de desconto em todo o site, até R$ 200")

    assert coupon.discount == ScrapedPercent(Decimal(10), Decimal(200))


def test_a_percent_with_a_decimal_comma_and_a_cap_with_cents_and_thousands() -> None:
    coupon = one_coupon("7,5% de desconto até R$ 1.250,50")

    assert coupon.discount == ScrapedPercent(Decimal("7.5"), Decimal("1250.50"))


def test_a_fixed_amount() -> None:
    assert one_coupon("R$ 50 de desconto").discount == ScrapedAmount(Decimal(50))


def test_a_fixed_amount_with_thousands_and_cents() -> None:
    assert one_coupon("R$ 1.250,50 de desconto").discount == ScrapedAmount(Decimal("1250.50"))


def test_free_shipping() -> None:
    assert one_coupon("Frete grátis para todo o Brasil").discount == ScrapedFreeShipping()


def test_a_minimum_amount() -> None:
    coupon = one_coupon("10% em compras acima de R$ 500")

    assert coupon.discount == ScrapedPercent(Decimal(10), None)
    assert coupon.minimum_amount == Decimal(500)
    assert coupon.scoped is False


def test_an_expiry_date() -> None:
    assert one_coupon("10% em todo o site, válido até 31/12/2026").expires_on == date(2026, 12, 31)


def test_a_card_without_an_expiry_has_none() -> None:
    assert one_coupon("10% em todo o site").expires_on is None


def test_the_code_is_read_as_the_page_shows_it() -> None:
    assert one_coupon("10% em todo o site", code="  tatu10 ").code.strip().upper() == "TATU10"


def test_cards_come_in_page_order_with_their_own_terms() -> None:
    read = read_of(card("A1", "5% em hardware"), card("B2", "R$ 50 de desconto"), card("C3", "Frete grátis"))

    assert [coupon.code for coupon in read.coupons] == ["A1", "B2", "C3"]
    assert [type(coupon.discount) for coupon in read.coupons] == [ScrapedPercent, ScrapedAmount, ScrapedFreeShipping]
    assert read.unreadable == 0


@pytest.mark.parametrize(
    "bad_card",
    [
        card("BAD", "Aproveite as ofertas da semana"),
        card("BAD", "10% em todo o site, válido até 31/02/2026"),
        card("BAD", "10% em todo o site, válido até 99/99/2026"),
        '<li data-cy="coupon-card"><p>10% em todo o site</p></li>',
        card("", "10% em todo o site"),
        card("   ", "10% em todo o site"),
    ],
    ids=["no discount", "impossible date", "month 99", "no code element", "blank code", "whitespace code"],
)
def test_an_unreadable_card_is_skipped_and_counted_while_the_others_still_give_coupons(bad_card: str) -> None:
    read = read_of(card("GOOD", "5% em hardware"), bad_card, card("FINE", "R$ 50 de desconto"))

    assert [coupon.code for coupon in read.coupons] == ["GOOD", "FINE"]
    assert read.unreadable == 1


def test_a_page_where_every_card_is_unreadable_is_still_a_read_with_zero_coupons() -> None:
    read = read_of(card("BAD", "Aproveite"), card("BAD2", "Veja mais"))

    assert read == CouponsRead((), 2)


def test_the_explicit_message_that_there_are_no_coupons_is_an_empty_ok() -> None:
    assert parse_promotions_page(loaded(pichau_promotions_page("empty"))) == Ok(CouponsRead(()))


def test_a_page_with_no_cards_and_no_such_message_is_unreadable() -> None:
    result = parse_promotions_page(loaded(pichau_promotions_page("unreadable")))

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE


def test_the_failure_detail_names_the_address_and_never_holds_page_content() -> None:
    result = parse_promotions_page(loaded(pichau_promotions_page("unreadable")))

    assert isinstance(result, Err)
    assert PROMOTIONS_URL in result.error.detail
    assert "Aproveite" not in result.error.detail


@pytest.mark.parametrize("status", [404, 410, 500, 503])
def test_an_error_status_is_a_failure(status: int) -> None:
    result = parse_promotions_page(loaded(pichau_promotions_page(), status=status))

    assert isinstance(result, Err)
    assert str(status) in result.error.detail


@pytest.mark.parametrize(
    "final_url",
    [
        "https://www.pichau.com.br/login",
        "https://www.pichau.com.br/",
        "https://www.pichau.com.br/promocoes-do-mes",
        "https://example.com/promocoes",
        "https://www.pichau.com.br.example.com/promocoes",
    ],
)
def test_a_redirect_away_from_the_promotions_page_is_unreadable(final_url: str) -> None:
    result = parse_promotions_page(loaded(pichau_promotions_page(), final_url=final_url))

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREADABLE


def test_a_trailing_slash_on_the_promotions_address_is_still_the_page() -> None:
    result = parse_promotions_page(loaded(pichau_promotions_page(), final_url=PROMOTIONS_URL + "/"))

    assert isinstance(result, Ok)
    assert len(result.value.coupons) == 1


def test_the_promotions_address_is_https_on_the_pichau_site() -> None:
    assert PROMOTIONS_URL == "https://www.pichau.com.br/promocoes"
