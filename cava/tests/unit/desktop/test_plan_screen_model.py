from dataclasses import replace
from datetime import date, datetime, timedelta
from typing import Any

import pytest

from cava.desktop.plan_screen_model import (
    DISMISSED_NOTE,
    INCOMPLETE_BANNER,
    NEWER_PLAN_NOTE,
    NOT_PROVEN_FLAG,
    NOTHING_TO_BUY,
    OPTIMISTIC_TITLE,
    STALE_FLAG,
    PlanScreenModel,
    build_plan_screen_model,
)
from tests.desktop_world import (
    CREATED,
    LIST_ID,
    NEWER_PLAN_ID,
    PLAN_ID,
    a_cheapest_per_item,
    a_late_item,
    a_plan,
    a_recorded_order_status,
    a_single_store,
    a_status,
    a_summary,
    an_accuracy,
    an_applied_coupon,
    an_extra,
    an_item,
    an_order,
    an_unfulfillable,
    an_unrecorded_order_status,
    money,
)


def model(**overrides: Any) -> PlanScreenModel:
    return build_plan_screen_model(a_plan(**overrides), None, ())


def test_totals_pay_now_cashback_real_total_and_the_optimistic_ones() -> None:
    built = model()
    assert built.totals.pay_now == "R$ 18.432,10"
    assert built.totals.cashback == "R$ 410,00"
    assert built.totals.real_total == "R$ 18.022,10"
    assert built.optimistic_totals.title == OPTIMISTIC_TITLE == "Se cupons não verificados funcionarem"
    assert built.optimistic_totals.pay_now == "R$ 17.900,00"
    assert built.optimistic_totals.cashback == "R$ 410,00"
    assert built.optimistic_totals.real_total == "R$ 17.490,00"


def test_both_total_blocks_are_shown_even_when_equal() -> None:
    plan = a_plan(
        optimistic_pay_now=money("18432.10"),
        optimistic_cashback=money("410.00"),
        optimistic_real_total=money("18022.10"),
    )
    built = build_plan_screen_model(plan, None, ())
    assert built.totals.pay_now == built.optimistic_totals.pay_now
    assert built.optimistic_totals.title == OPTIMISTIC_TITLE


def test_title_and_creation_time() -> None:
    built = model(name="Meu upgrade")
    assert built.title == "Meu upgrade"
    assert built.created == "Plano criado em 28/12/2026 10:00"
    assert built.plan_id == PLAN_ID
    assert built.shopping_list_id == LIST_ID


def test_data_as_of_is_shown_in_sao_paulo_time() -> None:
    assert model().data_as_of == "Dados de 20/12/2026 14:00"


def test_data_as_of_not_recorded() -> None:
    assert model(data_as_of=None).data_as_of == "Dados de: não registrado"


def test_no_flags_by_default() -> None:
    assert model().flags == ()


def test_stale_flag_only_when_the_plan_uses_stale_data() -> None:
    assert model(uses_stale_data=True).flags == (STALE_FLAG,)
    assert STALE_FLAG == "Dados desatualizados"
    assert model(uses_stale_data=False).flags == ()


def test_not_proven_optimal_flag_only_when_false() -> None:
    assert model(proven_optimal=False).flags == (NOT_PROVEN_FLAG,)
    assert NOT_PROVEN_FLAG == "Pode existir um plano mais barato (tempo esgotado)"
    assert model(proven_optimal=True).flags == ()
    assert model(proven_optimal=None).flags == ()


def test_both_flags_together() -> None:
    assert model(uses_stale_data=True, proven_optimal=False).flags == (STALE_FLAG, NOT_PROVEN_FLAG)


def test_no_deadline() -> None:
    built = model()
    assert built.deadline.summary == "Sem prazo"
    assert built.deadline.late_lines == ()


def test_deadline_met() -> None:
    built = model(deadline=date(2027, 1, 15), deadline_met=True)
    assert built.deadline.summary == "Prazo 15/01/2027: cumprido"
    assert built.deadline.late_lines == ()


def test_deadline_with_nothing_to_buy() -> None:
    built = model(deadline=date(2027, 1, 15), deadline_met=None)
    assert built.deadline.summary == "Prazo 15/01/2027: nada a comprar"


def test_deadline_missed_lists_each_late_item() -> None:
    late = (
        a_late_item("SSD", 2, date(2027, 1, 20), 5),
        a_late_item("RAM", 1, date(2027, 1, 16), 1, estimated=True),
    )
    built = model(deadline=date(2027, 1, 15), deadline_met=False, late_items=late)
    assert built.deadline.summary == "Prazo 15/01/2027: não cumprido"
    assert built.deadline.late_lines == (
        "SSD x2: chega em 20/01/2027 (5 dias de atraso)",
        "RAM x1: chega em 16/01/2027 (1 dia de atraso) (estimado)",
    )


@pytest.mark.parametrize(
    ("reason", "units", "expected"),
    [
        ("no_offers", None, "Linha 3: Placa de vídeo x2 - nenhuma oferta encontrada"),
        ("insufficient_stock", 1, "Linha 3: Placa de vídeo x2 - estoque insuficiente (há 1 unidade)"),
        ("insufficient_stock", 4, "Linha 3: Placa de vídeo x2 - estoque insuficiente (há 4 unidades)"),
        ("whatever", None, "Linha 3: Placa de vídeo x2 - motivo desconhecido (whatever)"),
    ],
)
def test_unfulfillable_lines(reason: str, units: int | None, expected: str) -> None:
    built = model(unfulfillable_lines=(an_unfulfillable(reason, units),), is_complete=False)
    assert [line.text for line in built.unfulfillable] == [expected]
    assert built.unfulfillable[0].line_number == 3


def test_complete_plan_has_no_banner_and_incomplete_has() -> None:
    assert model().incomplete_banner is None
    assert model(is_complete=False).incomplete_banner == INCOMPLETE_BANNER
    assert INCOMPLETE_BANNER == "Plano incompleto: algumas linhas não podem ser compradas"


def test_review_notice_is_verbatim() -> None:
    assert model(awaiting_review_notice="3 anúncios aguardam revisão").review_notice == "3 anúncios aguardam revisão"
    assert model().review_notice is None


def test_single_store_saving() -> None:
    built = model(single_store=a_single_store(), cheapest_per_item=a_cheapest_per_item("18000.00", "100.00", "0.5"))
    assert built.savings.single_store == "Mais barato em uma loja só (Kabum): R$ 19.000,00; economia R$ 977,90 (5,1%)"
    assert built.savings.cheapest_per_item == "Mais barato item a item: R$ 18.000,00; economia R$ 100,00 (0,5%)"


def test_no_single_store_sells_everything() -> None:
    assert model().savings.single_store == "Mais barato em uma loja só: nenhuma loja vende tudo"


def test_cheapest_per_item_unavailable() -> None:
    assert model().savings.cheapest_per_item == "Mais barato item a item: indisponível para este plano"


def test_a_negative_saving_is_shown() -> None:
    built = model(cheapest_per_item=a_cheapest_per_item("18000.00", "-50.00", "-0.3"))
    assert "economia -R$ 50,00 (-0,3%)" in built.savings.cheapest_per_item


def test_order_lines_payment_and_totals() -> None:
    item = an_item("Ryzen", 3, "1000.00")
    built = model(source_orders=(an_order("Kabum", (item,), shipping="30.00", cashback="10.00", payment="card"),))
    order = built.orders[0]
    assert order.order_number == 1
    assert order.title == "Kabum"
    assert order.payment == "Cartão"
    assert order.lines == ("3 x Ryzen - R$ 1.000,00 cada = R$ 3.000,00",)
    assert order.total == "R$ 3.030,00"
    assert order.cashback == "R$ 10,00"
    assert order.real_total == "R$ 3.020,00"
    assert built.orders_empty_text is None


def test_pix_payment_name() -> None:
    assert model().orders[0].payment == "PIX"


def test_shipping_free_and_basis() -> None:
    free = model(source_orders=(an_order(shipping="0.00", shipping_basis="rule"),)).orders[0]
    assert free.shipping == "Frete: R$ 0,00 (frete grátis, regra)"
    paid = model(source_orders=(an_order(shipping="29.90", shipping_basis="estimate"),)).orders[0]
    assert paid.shipping == "Frete: R$ 29,90 (estimado)"
    quoted = model(source_orders=(an_order(shipping="29.90", shipping_basis="quote"),)).orders[0]
    assert quoted.shipping == "Frete: R$ 29,90 (cotado)"
    unknown = model(source_orders=(an_order(shipping="29.90", shipping_basis=None),)).orders[0]
    assert unknown.shipping == "Frete: R$ 29,90"


def test_coupons_discount_and_free_shipping_coupon() -> None:
    order = an_order(
        items=(an_item(unit_price="1000.00"),),
        coupons=(an_applied_coupon("OFF150", "150.00"),),
        free_shipping_coupon="FRETE",
    )
    shown = model(source_orders=(order,)).orders[0]
    assert shown.coupons == ("cupom OFF150: -R$ 150,00", "cupom FRETE: frete grátis")
    assert shown.discount == "R$ 150,00"


def test_no_discount_when_no_coupon() -> None:
    assert model().orders[0].discount is None
    assert model().orders[0].coupons == ()


def test_extras_are_listed_apart() -> None:
    order = an_order(extras=(an_extra("Pasta térmica", 2, "20.00"),))
    assert model(source_orders=(order,)).orders[0].extras == ("2 x Pasta térmica (extra) - R$ 20,00 cada = R$ 40,00",)


def test_optimistic_order_total_only_when_it_differs() -> None:
    same = model(source_orders=(an_order(),)).orders[0]
    assert same.optimistic_total is None
    differs = model(source_orders=(an_order(optimistic_total="1900.00"),)).orders[0]
    assert differs.optimistic_total == (
        "Se cupons não verificados funcionarem: total R$ 1.900,00, total real R$ 1.900,00"
    )


def test_expected_arrival_with_estimated_mark() -> None:
    items = (an_item(arrival=date(2027, 1, 10)), an_item(arrival=date(2027, 1, 12), estimated=True))
    assert model(source_orders=(an_order(items=items),)).orders[0].arrival == "Chegada prevista: 12/01/2027 (estimado)"
    sure = (an_item(arrival=date(2027, 1, 10)),)
    assert model(source_orders=(an_order(items=sure),)).orders[0].arrival == "Chegada prevista: 10/01/2027"


def test_arrival_unknown_is_not_shown() -> None:
    assert model().orders[0].arrival is None


def test_a_plan_without_orders_says_there_is_nothing_to_buy() -> None:
    built = model(
        source_orders=(),
        pay_now=money("0"),
        cashback=money("0"),
        real_total=money("0"),
        optimistic_pay_now=money("0"),
        optimistic_cashback=money("0"),
        optimistic_real_total=money("0"),
        deadline=date(2027, 1, 15),
        deadline_met=None,
    )
    assert built.orders == ()
    assert built.orders_empty_text == NOTHING_TO_BUY == "Nada a comprar"
    assert built.totals.pay_now == "R$ 0,00"
    assert built.deadline.summary == "Prazo 15/01/2027: nada a comprar"


def test_old_plans_with_missing_fields_do_not_raise() -> None:
    plan = a_plan(
        proven_optimal=None,
        single_store=None,
        cheapest_per_item=None,
        data_as_of=None,
        listings_awaiting_review=None,
        awaiting_review_notice=None,
        source_orders=(an_order(shipping_basis=None),),
    )
    built = build_plan_screen_model(plan, None, ())
    assert built.flags == ()
    assert built.orders[0].arrival is None


def test_a_fresh_plan_offers_to_mark_every_order() -> None:
    built = model()
    assert [order.can_mark_bought for order in built.orders] == [True, True]
    assert built.read_only is False
    assert built.read_only_note is None
    assert built.can_replan is False
    assert built.can_dismiss is False
    assert built.accuracy is None


def test_a_recorded_order_shows_the_deviation_and_offers_no_button() -> None:
    status = a_status(
        (
            a_recorded_order_status(1, tracking="BR123", shipping_deviation="5.00", shipping_percent="16.67"),
            an_unrecorded_order_status(2),
        )
    )
    built = build_plan_screen_model(a_plan(), status, ())
    first, second = built.orders
    assert first.can_mark_bought is False
    assert first.purchase is not None
    assert first.purchase.paid == "Comprado: R$ 4.230,00 (previsto R$ 4.196,70)"
    assert first.purchase.deviation == "Desvio: +R$ 33,30 (+0,8%)"
    assert first.purchase.shipping_deviation == "Desvio do frete: +R$ 5,00 (+16,7%)"
    assert first.purchase.tracking == "Rastreio: BR123"
    assert first.purchase.flag is None
    assert second.can_mark_bought is True
    assert second.purchase is None


def test_a_deviation_without_percent_shows_no_percent() -> None:
    status = a_status((a_recorded_order_status(1, percent=None),))
    purchase = build_plan_screen_model(a_plan(), status, ()).orders[0].purchase
    assert purchase is not None
    assert purchase.deviation == "Desvio: +R$ 33,30"
    assert purchase.shipping_deviation is None
    assert purchase.tracking is None


def test_a_negative_deviation_is_shown_with_a_minus() -> None:
    status = a_status((a_recorded_order_status(1, paid="4000.00", deviation="-196.70", percent="-4.69"),))
    purchase = build_plan_screen_model(a_plan(), status, ()).orders[0].purchase
    assert purchase is not None
    assert purchase.deviation == "Desvio: -R$ 196,70 (-4,7%)"


def test_deviation_over_the_target_is_flagged_informationally() -> None:
    status = a_status((a_recorded_order_status(1, deviation="100.00", percent="2.38"),))
    purchase = build_plan_screen_model(a_plan(), status, ()).orders[0].purchase
    assert purchase is not None
    assert purchase.flag == "acima de 2,00% do previsto"


def test_deviation_at_the_target_is_not_flagged() -> None:
    status = a_status((a_recorded_order_status(1, deviation="80.00", percent="2.00"),))
    purchase = build_plan_screen_model(a_plan(), status, ()).orders[0].purchase
    assert purchase is not None
    assert purchase.flag is None


def test_accuracy_line_over_the_recorded_orders() -> None:
    status = a_status((a_recorded_order_status(1), an_unrecorded_order_status(2)))
    built = build_plan_screen_model(a_plan(), status, ())
    assert built.accuracy == "Precisão do plano: previsto R$ 4.196,70; pago R$ 4.230,00; desvio +R$ 33,30 (+0,8%)"


def test_accuracy_line_without_percent() -> None:
    status = a_status((a_recorded_order_status(1),), accuracy=an_accuracy(percent=None))
    built = build_plan_screen_model(a_plan(), status, ())
    assert built.accuracy == "Precisão do plano: previsto R$ 4.196,70; pago R$ 4.230,00; desvio +R$ 33,30"


def test_no_accuracy_line_when_nothing_is_recorded() -> None:
    status = a_status((an_unrecorded_order_status(1),))
    assert build_plan_screen_model(a_plan(), status, ()).accuracy is None


def test_replan_and_dismiss_need_a_recorded_order_on_a_to_buy_list() -> None:
    recorded = a_status((a_recorded_order_status(1), an_unrecorded_order_status(2)))
    built = build_plan_screen_model(a_plan(), recorded, ())
    assert built.can_replan is True
    assert built.can_dismiss is True
    none_recorded = a_status((an_unrecorded_order_status(1),))
    other = build_plan_screen_model(a_plan(), none_recorded, ())
    assert other.can_replan is False
    assert other.can_dismiss is False


def test_dismissed_list_is_read_only_with_its_reason() -> None:
    status = a_status((a_recorded_order_status(1),), status="dismissed", dismissal_reason="desisti")
    built = build_plan_screen_model(a_plan(), status, ())
    assert built.read_only is True
    assert built.read_only_note == "Lista dispensada: desisti"
    assert built.can_replan is False
    assert built.can_dismiss is False
    assert all(order.can_mark_bought is False for order in built.orders)


def test_dismissed_list_without_a_reason_uses_the_plain_note() -> None:
    status = a_status((), status="dismissed", dismissal_reason=None)
    assert build_plan_screen_model(a_plan(), status, ()).read_only_note == DISMISSED_NOTE == "Lista dispensada."


def test_a_plan_that_is_not_the_latest_of_a_marked_list_is_read_only() -> None:
    status = a_status((a_recorded_order_status(1),), plan_id=NEWER_PLAN_ID)
    built = build_plan_screen_model(a_plan(), status, ())
    assert built.read_only is True
    assert built.read_only_note == NEWER_PLAN_NOTE == "Há um plano mais novo para esta lista."
    assert all(order.can_mark_bought is False for order in built.orders)
    assert all(order.purchase is None for order in built.orders)
    assert built.can_replan is False


def test_a_never_marked_list_is_read_only_when_a_newer_plan_of_it_exists() -> None:
    newer = a_summary(NEWER_PLAN_ID, created=CREATED + timedelta(hours=1))
    built = build_plan_screen_model(a_plan(), None, (newer, a_summary(PLAN_ID)))
    assert built.read_only_note == NEWER_PLAN_NOTE


def test_a_never_marked_list_is_latest_when_no_newer_plan_exists() -> None:
    older = a_summary(NEWER_PLAN_ID, created=CREATED - timedelta(hours=1))
    other_list = a_summary(NEWER_PLAN_ID, list_id=PLAN_ID, created=CREATED + timedelta(hours=1))
    built = build_plan_screen_model(a_plan(), None, (older, other_list, a_summary(PLAN_ID)))
    assert built.read_only is False


def test_history_rows_keep_the_order_given() -> None:
    first = a_summary(PLAN_ID, name="Lista A", created=datetime(2026, 12, 28, 10, 0, tzinfo=CREATED.tzinfo))
    second = a_summary(NEWER_PLAN_ID, name="Lista B", created=CREATED - timedelta(days=1), real_total="1234.56")
    built = build_plan_screen_model(a_plan(), None, (first, second))
    assert [row.plan_id for row in built.history] == [PLAN_ID, NEWER_PLAN_ID]
    assert built.history[1].text == "Lista B - 27/12/2026 10:00 - Total real R$ 1.234,56"


def test_the_model_is_frozen() -> None:
    built = model()
    with pytest.raises(AttributeError):
        built.title = "x"  # type: ignore[misc]
    assert replace(built, title="x").title == "x"
