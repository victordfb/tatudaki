from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.discounts.application.commands.add_coupon import AddCoupon, CouponAlreadyExists, InvalidCoupon
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import CouponExpired, CouponNotFound, VerifyCoupon
from cava.core.discounts.application.queries.list_coupons import ListCoupons
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.coupons_model import CouponForm, build_coupon_rows
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.formatting import INVALID_AMOUNT, INVALID_DATE, INVALID_PERCENT
from cava.desktop.messages import (
    COUPON_FIELD_BASE_MISSING,
    COUPON_FIELD_CODE_MISSING,
    COUPON_FIELD_SOURCE_MISSING,
    COUPON_FIELD_VALUE_MISSING,
    UNEXPECTED_ERROR,
)
from tests.desktop_review_world import a_coupon, a_source
from tests.desktop_world import FakeMediator

OPERATOR = "victor"
SOURCES = (a_source("kabum", "Kabum"), a_source("pichau", "Pichau"))


def a_form(**overrides: object) -> CouponForm:
    fields: dict[str, object] = {"source": "Kabum", "code": "VERAO10", "value": "10"}
    fields.update(overrides)
    return CouponForm(**fields)  # type: ignore[arg-type]


def build(*lists: tuple[object, ...]) -> tuple[CouponsViewModel, FakeMediator]:
    mediator = FakeMediator().reply(ListCoupons, *(lists or ((),))).reply(ListSourcesHealth, SOURCES)
    return CouponsViewModel(mediator, ImmediateDispatcher(), OPERATOR), mediator


def at(day: int, month: int = 1, year: int = 2027) -> datetime:
    return datetime(year, month, day, 23, 59, tzinfo=BUSINESS_TIME_ZONE)


def test_rows_show_percent_with_cap_amount_and_free_shipping() -> None:
    rows = build_coupon_rows(
        (
            a_coupon("A", kind="percent", percent="10", cap="50.00"),
            a_coupon("B", kind="amount", percent=None, cap=None, amount="20.00"),
            a_coupon("C", kind="free_shipping", percent=None, cap=None),
        )
    )

    assert [row.discount for row in rows] == ["10% (teto R$ 50,00)", "R$ 20,00", "Frete grátis"]


def test_a_percent_without_a_cap_and_a_decimal_percent() -> None:
    rows = build_coupon_rows((a_coupon("A", percent="10", cap=None), a_coupon("B", percent="3.5", cap=None)))

    assert [row.discount for row in rows] == ["10%", "3,5%"]


def test_verification_texts() -> None:
    rows = build_coupon_rows(
        (
            a_coupon("V", verification="verified", verified_until=at(4)),
            a_coupon("U", verification="unverified"),
            a_coupon("F", verification="failed"),
            a_coupon("E", verification="verified", verified_until=at(4), is_expired=True),
        )
    )

    assert [row.verification for row in rows] == ["Verificado até 04/01/2027", "Não verificado", "Falhou", "Expirado"]
    assert [row.is_expired for row in rows] == [False, False, False, True]
    assert [row.is_failed for row in rows] == [False, False, True, False]


def test_a_lapsed_verification_shows_not_verified() -> None:
    row = build_coupon_rows((a_coupon(verification="unverified", verified_until=at(4)),))[0]

    assert row.verification == "Não verificado"


def test_source_seller_expiry_and_origin_columns() -> None:
    rows = build_coupon_rows(
        (
            a_coupon("A", seller=None, expires_at=None),
            a_coupon("B", seller="Loja X", expires_at=at(31, 12, 2026)),
            a_coupon("C", provenance="scraped", origin="pichau-promotions"),
            a_coupon("D", provenance="scraped", origin=None),
            a_coupon("E", provenance="account"),
        )
    )

    assert rows[0].seller == "a própria loja"
    assert rows[0].expiry == "sem validade"
    assert rows[0].origin == "Manual"
    assert rows[1].seller == "Loja X"
    assert rows[1].expiry == "31/12/2026"
    assert rows[2].origin == "Coletado (pichau-promotions)"
    assert rows[3].origin == "Coletado"
    assert rows[4].origin == "Conta"


def test_nothing_is_sent_at_construction() -> None:
    _, mediator = build(())

    assert mediator.sent == []


def test_refresh_reads_the_coupons_and_the_source_names() -> None:
    view_model, mediator = build((a_coupon(),))

    view_model.refresh()

    assert mediator.sent == [ListCoupons(), ListSourcesHealth()]
    assert [row.code for row in view_model.rows] == ["VERAO10"]
    assert view_model.sources == ("Kabum", "Pichau")
    assert view_model.state == "ready"


def test_the_form_becomes_an_add_coupon_command() -> None:
    form = a_form(code=" verao10 ", cap="50,00", expires_on="31/12/2026")

    result = form.to_command(OPERATOR)

    assert result == Ok(
        AddCoupon(
            source="Kabum",
            code="verao10",
            recorded_by=OPERATOR,
            discount_kind="percent",
            percent=Decimal("10"),
            cap=Decimal("50.00"),
            eligibility_known=True,
            expires_on=date(2026, 12, 31),
        )
    )


def test_an_amount_coupon_uses_the_value_as_money_and_ignores_the_cap() -> None:
    result = a_form(discount_kind="amount", value="1.230,50", cap="99,00").to_command(OPERATOR)

    assert isinstance(result, Ok)
    assert result.value.amount == Decimal("1230.50")
    assert result.value.percent is None
    assert result.value.cap is None


def test_a_free_shipping_coupon_needs_no_value() -> None:
    result = a_form(discount_kind="free_shipping", value="").to_command(OPERATOR)

    assert isinstance(result, Ok)
    assert (result.value.discount_kind, result.value.percent, result.value.amount) == ("free_shipping", None, None)


def test_optional_fields_and_the_tri_state_reach_the_command() -> None:
    form = a_form(
        seller=" Loja X ",
        minimum="100,00",
        minimum_base="whole_order",
        stackable="yes",
        multi_use=True,
        cashback_provider=" Méliuz ",
    )

    result = form.to_command(OPERATOR)

    assert isinstance(result, Ok)
    command = result.value
    assert command.seller == "Loja X"
    assert command.minimum_amount == Decimal("100.00")
    assert command.minimum_base == "whole_order"
    assert command.stackable is True
    assert command.multi_use is True
    assert command.cashback_provider == "Méliuz"
    assert command.eligible_product_ids is None
    assert command.eligibility_known is True


@pytest.mark.parametrize(("choice", "expected"), [("unknown", None), ("yes", True), ("no", False)])
def test_stackable_is_a_tri_state(choice: str, expected: bool | None) -> None:
    result = a_form(stackable=choice).to_command(OPERATOR)

    assert isinstance(result, Ok)
    assert result.value.stackable is expected


def test_blank_optional_fields_become_none() -> None:
    result = a_form(seller="  ", cashback_provider="", expires_on="  ").to_command(OPERATOR)

    assert isinstance(result, Ok)
    assert (result.value.seller, result.value.cashback_provider, result.value.expires_on) == (None, None, None)
    assert (result.value.minimum_amount, result.value.minimum_base) == (None, None)


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"source": " "}, COUPON_FIELD_SOURCE_MISSING),
        ({"code": "   "}, COUPON_FIELD_CODE_MISSING),
        ({"value": ""}, COUPON_FIELD_VALUE_MISSING),
        ({"value": "150"}, INVALID_PERCENT),
        ({"value": "0"}, INVALID_PERCENT),
        ({"value": "-5"}, INVALID_PERCENT),
        ({"value": "abc"}, INVALID_PERCENT),
        ({"discount_kind": "amount", "value": ""}, COUPON_FIELD_VALUE_MISSING),
        ({"discount_kind": "amount", "value": "abc"}, INVALID_AMOUNT),
        ({"discount_kind": "amount", "value": "0"}, INVALID_AMOUNT),
        ({"cap": "xyz"}, INVALID_AMOUNT),
        ({"minimum": "100,00", "minimum_base": ""}, COUPON_FIELD_BASE_MISSING),
        ({"minimum": "xyz", "minimum_base": "whole_order"}, INVALID_AMOUNT),
        ({"expires_on": "2026-12-31"}, INVALID_DATE),
        ({"expires_on": "31/02/2027"}, INVALID_DATE),
    ],
)
def test_local_validation_refuses_with_a_pt_br_message(overrides: dict[str, object], message: str) -> None:
    assert a_form(**overrides).to_command(OPERATOR) == Err(message)


def test_an_invalid_form_sends_nothing_and_shows_the_error() -> None:
    view_model, mediator = build(())

    view_model.add(a_form(value="150"))

    assert mediator.sent == []
    assert view_model.error == INVALID_PERCENT
    assert view_model.message is None


def test_a_valid_form_sends_add_coupon_then_reads_the_list_again() -> None:
    view_model, mediator = build((a_coupon(),))
    mediator.reply(AddCoupon, uuid4())

    view_model.add(a_form(code=" verao10 ", cap="50,00", expires_on="31/12/2026"))

    assert [type(request) for request in mediator.sent] == [AddCoupon, ListCoupons, ListSourcesHealth]
    command = mediator.sent_of(AddCoupon)[0]
    assert (command.source, command.code, command.recorded_by) == ("Kabum", "verao10", OPERATOR)
    assert command.cap == Decimal("50.00")
    assert command.expires_on == date(2026, 12, 31)
    assert view_model.message == "Cupom adicionado."
    assert view_model.error is None
    assert [row.code for row in view_model.rows] == ["VERAO10"]


def test_a_new_valid_add_clears_the_previous_local_error() -> None:
    view_model, mediator = build(())
    mediator.reply(AddCoupon, uuid4())
    view_model.add(a_form(value="150"))

    view_model.add(a_form())

    assert view_model.error is None


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (CouponAlreadyExists(uuid4()), "Já existe um cupom igual, ainda válido."),
        (InvalidCoupon("the english reason"), "Os dados do cupom não são válidos."),
    ],
)
def test_add_errors_are_translated_and_never_show_the_english_reason(error: object, message: str) -> None:
    view_model, mediator = build(())
    mediator.reply(AddCoupon, Err(error))

    view_model.add(a_form())

    assert view_model.error == message
    assert view_model.message is None
    assert view_model.state == "error"


def test_verify_sends_the_command_and_the_list_then_shows_verified() -> None:
    coupon = a_coupon()
    verified = a_coupon(coupon_id=coupon.coupon_id, verification="verified", verified_until=at(4))
    view_model, mediator = build((coupon,), (verified,))
    view_model.refresh()
    mediator.sent.clear()
    mediator.reply(VerifyCoupon, object())

    view_model.verify(coupon.coupon_id)

    assert mediator.sent[0] == VerifyCoupon(coupon.coupon_id, OPERATOR)
    assert view_model.rows[0].verification == "Verificado até 04/01/2027"
    assert view_model.message == "Cupom verificado: vale por 7 dias."


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (CouponExpired(uuid4()), "O cupom expirou e não pode ser verificado."),
        (CouponNotFound(uuid4()), "O cupom não foi encontrado."),
    ],
)
def test_verify_errors_are_translated_and_the_list_stays(error: object, message: str) -> None:
    coupon = a_coupon()
    view_model, mediator = build((coupon,))
    view_model.refresh()
    mediator.reply(VerifyCoupon, Err(error))

    view_model.verify(coupon.coupon_id)

    assert view_model.error == message
    assert [row.code for row in view_model.rows] == ["VERAO10"]


def test_mark_failed_sends_the_note_and_the_row_shows_failed() -> None:
    coupon = a_coupon()
    failed = a_coupon(coupon_id=coupon.coupon_id, verification="failed")
    view_model, mediator = build((coupon,), (failed,))
    view_model.refresh()
    mediator.sent.clear()
    mediator.reply(MarkCouponFailed, None)

    view_model.mark_failed(coupon.coupon_id, " não aplicou ")

    assert mediator.sent[0] == MarkCouponFailed(coupon.coupon_id, OPERATOR, "não aplicou")
    assert view_model.rows[0].verification == "Falhou"
    assert view_model.message == "Cupom marcado como falho."


def test_mark_failed_with_a_blank_note_sends_none() -> None:
    coupon = a_coupon()
    view_model, mediator = build((coupon,))
    mediator.reply(MarkCouponFailed, None)

    view_model.mark_failed(coupon.coupon_id, "   ")
    view_model.mark_failed(coupon.coupon_id)

    assert [request.note for request in mediator.sent_of(MarkCouponFailed)] == [None, None]


def test_an_unexpected_exception_shows_the_unexpected_message_and_still_reads_the_list() -> None:
    view_model, mediator = build((a_coupon(),))
    mediator.reply(AddCoupon, RuntimeError("boom"))

    view_model.add(a_form())

    assert view_model.error == UNEXPECTED_ERROR
    assert len(view_model.rows) == 1


def test_a_failed_list_read_keeps_the_previous_rows_and_shows_the_error() -> None:
    view_model, mediator = build((a_coupon(),))
    view_model.refresh()
    mediator.reply(ListCoupons, RuntimeError("boom"))

    view_model.refresh()

    assert view_model.state == "error"
    assert view_model.error == UNEXPECTED_ERROR
    assert len(view_model.rows) == 1
