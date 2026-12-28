from dataclasses import dataclass, field
from datetime import date
from uuid import uuid4

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.core.planning.application.commands.create_buy_plan import BuyPlanCreated, CreateBuyPlan, ShoppingListLine
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.application.queries.read_shopping_list import ReadShoppingList, ShoppingListRead
from cava.core.purchasing.application.commands.mark_list_to_buy import ListMarkedToBuy, MarkListToBuy
from cava.core.purchasing.application.commands.record_purchase import PurchaseRecorded, RecordPurchase
from cava.core.purchasing.application.queries.get_purchase_status import GetPurchaseStatus, PurchaseListNotMarked
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.plan_view_model import PlanViewModel
from cava.desktop.shopping_list_view_model import ShoppingListViewModel
from tests.desktop_world import (
    LIST_ID,
    NOW,
    PLAN_ID,
    FakeMediator,
    a_cheapest_per_item,
    a_clock,
    a_late_item,
    a_plan,
    a_recorded_order_status,
    a_single_store,
    a_status,
    a_summary,
    an_order,
    an_unrecorded_order_status,
    money,
)

scenarios("desktop.feature")


@dataclass
class Window:
    mediator: FakeMediator = field(default_factory=FakeMediator)
    shopping: ShoppingListViewModel | None = None
    plan: PlanViewModel | None = None
    dialog_message: str | None = None


@pytest.fixture
def window() -> Window:
    return Window()


def _zero_created(deadline_met: bool | None) -> BuyPlanCreated:
    zero = Money.zero()
    return BuyPlanCreated(PLAN_ID, LIST_ID, zero, zero, zero, deadline_met, True, True)


def _shopping(window: Window) -> ShoppingListViewModel:
    if window.shopping is None:
        window.shopping = ShoppingListViewModel(window.mediator, ImmediateDispatcher(), a_clock())
    return window.shopping


@given(parsers.parse("the clock is {text}"))
def _clock(text: str) -> None:
    assert text == "28/12/2026 14:30"
    assert a_clock().now() == NOW


@given(parsers.parse("the pasted list has {count:d} lines of quantity {quantity:d}"))
def _pasted_list(window: Window, count: int, quantity: int) -> None:
    text = "\n".join(f"{quantity}; 789000000000{n}; ; ; ; ; no" for n in range(count))
    _shopping(window).text = text
    lines = tuple(ShoppingListLine(f"Item {n}", quantity) for n in range(count))
    window.mediator.reply(ReadShoppingList, ShoppingListRead(lines))


@given(parsers.parse('the deadline field says "{text}"'))
def _deadline_field(window: Window, text: str) -> None:
    _shopping(window).deadline_text = text


@given(
    parsers.parse("the planner will answer with a plan of {orders:d} orders that misses the deadline by {days:d} days")
)
def _planner_answer(window: Window, orders: int, days: int) -> None:
    source_orders = tuple(
        an_order(name, total=total, payment=payment)
        for name, total, payment in (("Kabum", "10000.00", "pix"), ("Pichau", "8432.10", "card"))[:orders]
    )
    plan = a_plan(
        source_orders,
        deadline=date(2027, 1, 15),
        deadline_met=False,
        late_items=(a_late_item("SSD", 2, date(2027, 1, 20), days),),
        single_store=a_single_store(),
        cheapest_per_item=a_cheapest_per_item(),
    )
    window.mediator.reply(CreateBuyPlan, _zero_created(False))
    window.mediator.reply(GetPlan, plan)


@when(parsers.parse('Victor clicks "{label}"'))
def _click(window: Window, label: str) -> None:
    assert label == "Planejar"
    _shopping(window).plan()


@then(parsers.parse("the requests sent were {names} in that order"))
def _requests_sent(window: Window, names: str) -> None:
    expected = [name.strip() for name in names.replace(" and ", ", ").split(",")]
    assert [type(request).__name__ for request in window.mediator.sent] == expected


@then(parsers.parse("the plan was created with {count:d} lines of quantity {quantity:d} and the deadline {text}"))
def _created_with(window: Window, count: int, quantity: int, text: str) -> None:
    request = window.mediator.sent_of(CreateBuyPlan)[0]
    assert len(request.lines) == count
    assert {line.quantity for line in request.lines} == {quantity}
    assert request.deadline == date(2027, 1, 15)
    assert text == "15/01/2027"
    assert request.mode == "purchase"
    assert request.include_stale is False


@then(parsers.parse('the window state is "{state}"'))
def _state(window: Window, state: str) -> None:
    assert _shopping(window).state == state


@then(parsers.parse('the window state is "{state}" with the message "{message}"'))
def _state_with_message(window: Window, state: str, message: str) -> None:
    assert _shopping(window).state == state
    assert _shopping(window).message == message


def _screen(window: Window):  # type: ignore[no-untyped-def]
    screen = _shopping(window).plan_screen
    assert screen is not None
    return screen


@then(parsers.parse("the plan screen shows {count:d} source orders"))
def _order_count(window: Window, count: int) -> None:
    assert len(_screen(window).orders) == count


@then(parsers.parse('the plan screen shows pay now "{pay}", cashback "{cashback}" and real total "{real}"'))
def _totals(window: Window, pay: str, cashback: str, real: str) -> None:
    totals = _screen(window).totals
    assert (totals.pay_now, totals.cashback, totals.real_total) == (pay, cashback, real)


@then(parsers.parse('the plan screen shows the deadline status "{text}"'))
def _deadline_status(window: Window, text: str) -> None:
    assert _screen(window).deadline.summary == text


@then(parsers.parse('the plan screen shows the late item "{text}"'))
def _late_item(window: Window, text: str) -> None:
    assert text in _screen(window).deadline.late_lines


@then(parsers.parse('the plan screen shows the data age "{text}"'))
def _data_age(window: Window, text: str) -> None:
    assert _screen(window).data_as_of == text


@then("the plan screen shows both savings")
def _savings(window: Window) -> None:
    savings = _screen(window).savings
    assert savings.single_store.startswith("Mais barato em uma loja só (Kabum): R$ 19.000,00; economia R$ 977,90")
    assert savings.cheapest_per_item.startswith("Mais barato item a item: R$ 18.000,00; economia -R$ 50,00")


@then("no request was sent")
def _nothing_sent(window: Window) -> None:
    assert window.mediator.sent == []


@given(parsers.parse("the plan screen is open on a plan whose order 1 is planned at {amount}"))
def _plan_screen_open(window: Window, amount: str) -> None:
    assert amount == "R$ 4.196,70"
    mediator = window.mediator
    mediator.reply(GetPlan, a_plan())
    mediator.reply(ListPlans, (a_summary(),))
    mediator.reply(GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)))
    mediator.reply(MarkListToBuy, ListMarkedToBuy(LIST_ID, PLAN_ID, 1, NOW, "victor", False, "desktop"))
    mediator.reply(RecordPurchase, _recorded())
    window.plan = PlanViewModel(mediator, ImmediateDispatcher(), "victor")
    window.plan.show(a_plan())
    mediator.sent.clear()
    mediator.reply(
        GetPurchaseStatus,
        a_status((a_recorded_order_status(1, planned="4196.70"), an_unrecorded_order_status(2, "8000.00"))),
    )


def _recorded() -> PurchaseRecorded:
    return PurchaseRecorded(
        purchase_id=uuid4(),
        shopping_list_id=LIST_ID,
        plan_id=PLAN_ID,
        order_number=1,
        planned_total=money("4196.70"),
        amount_paid=money("4230.00"),
        deviation_amount=money("33.30"),
        deviation_percent=None,
        planned_shipping=Money.zero(),
        shipping_paid=None,
        shipping_deviation_amount=None,
        shipping_deviation_percent=None,
        tracking=None,
        placed_at=NOW,
        recorded_at=NOW,
        recorded_by="victor",
        frozen_at=NOW,
        coupon_codes=(),
        coupon_results=(),
        warnings=(),
        replayed=False,
    )


@when(parsers.parse('Victor marks order {number:d} as bought paying "{amount}"'))
def _mark_bought(window: Window, number: int, amount: str) -> None:
    assert window.plan is not None
    window.dialog_message = window.plan.mark_bought(number, amount)


@then(parsers.parse("order {number:d} shows {text}"))
def _order_shows(window: Window, number: int, text: str) -> None:
    assert window.plan is not None
    assert window.plan.model is not None
    purchase = window.plan.model.orders[number - 1].purchase
    assert purchase is not None
    assert text.strip('"') in (purchase.paid, purchase.deviation)


@then(parsers.parse("order {number:d} offers no buy button"))
def _no_button(window: Window, number: int) -> None:
    assert window.plan is not None
    assert window.plan.model is not None
    assert window.plan.model.orders[number - 1].can_mark_bought is False


@then(parsers.parse("order {number:d} still offers the buy button"))
def _button(window: Window, number: int) -> None:
    assert window.plan is not None
    assert window.plan.model is not None
    assert window.plan.model.orders[number - 1].can_mark_bought is True


@then(parsers.parse('the dialog stays open with "{message}"'))
def _dialog_open(window: Window, message: str) -> None:
    assert window.dialog_message == message
