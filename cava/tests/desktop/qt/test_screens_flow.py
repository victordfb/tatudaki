import logging
import threading
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QDialog, QGroupBox

from cava.core.planning.application.commands.create_buy_plan import (
    BuyPlanCreated,
    CreateBuyPlan,
    MissingShippingFees,
    ShoppingListLine,
)
from cava.core.planning.application.commands.replan_remaining import RemainingReplanned, ReplanRemaining
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.application.queries.read_shopping_list import (
    ReadShoppingList,
    ShoppingListRead,
    UnreadableShoppingList,
)
from cava.core.purchasing.application.commands.dismiss_purchase_list import (
    DismissPurchaseList,
    PurchaseListDismissed,
)
from cava.core.purchasing.application.commands.mark_list_to_buy import ListMarkedToBuy, MarkListToBuy
from cava.core.purchasing.application.commands.record_purchase import PurchaseRecorded, RecordPurchase
from cava.core.purchasing.application.queries.get_purchase_status import (
    GetPurchaseStatus,
    PurchaseListNotMarked,
)
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import (
    FIX_SETTINGS,
    MARK_BOUGHT,
    PLAN_BUTTON,
    PLANNING,
    UNEXPECTED_ERROR,
    UNREADABLE_FILE,
    describe_error,
)
from cava.desktop.qt.main_window import MainWindow
from cava.desktop.qt.plan_widget import PlanWidget
from cava.desktop.qt.record_purchase_dialog import DismissDialog, RecordPurchaseDialog
from cava.desktop.qt.screens import PLAN_ID as PLAN_SCREEN
from cava.desktop.qt.screens import SHOPPING_LIST_ID, ScreenContext, default_screens
from cava.desktop.qt.shopping_list_widget import ShoppingListWidget
from tests.desktop_world import (
    LIST_ID,
    NEWER_PLAN_ID,
    NOW,
    PLAN_ID,
    FakeMediator,
    a_cheapest_per_item,
    a_plan,
    a_recorded_order_status,
    a_single_store,
    a_status,
    a_summary,
    an_order,
    an_unrecorded_order_status,
)
from tests.qt_world import a_runtime, pump

EIGHT_LINES = "\n".join(f"3; 789000000000{n}; ; ; ; ; no" for n in range(8))
INVALID_AMOUNT = "Valor inválido. Use o formato R$ 1.234,56."


def eight_lines() -> tuple[ShoppingListLine, ...]:
    return tuple(ShoppingListLine(f"Item {number}", 3) for number in range(1, 9))


def created(plan_id: Any = PLAN_ID) -> BuyPlanCreated:
    zero = Money.zero()
    return BuyPlanCreated(plan_id, uuid4(), zero, zero, zero, None, True, True)


def marked() -> ListMarkedToBuy:
    return ListMarkedToBuy(LIST_ID, PLAN_ID, 1, NOW, "victor", False, "desktop")


def recorded() -> PurchaseRecorded:
    zero = Money.zero()
    return PurchaseRecorded(
        purchase_id=uuid4(),
        shopping_list_id=LIST_ID,
        plan_id=PLAN_ID,
        order_number=1,
        planned_total=Money.of("4196.70"),
        amount_paid=Money.of("4230.00"),
        deviation_amount=Money.of("33.30"),
        deviation_percent=None,
        planned_shipping=zero,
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


def the_plan(**overrides: Any) -> Any:
    orders = (an_order("Kabum", total="4196.70"), an_order("Pichau", total="3000.00", payment="card"))
    return a_plan(orders=orders, **overrides)


def a_working_mediator(plan: Any = None) -> FakeMediator:
    return (
        FakeMediator()
        .reply(ReadShoppingList, ShoppingListRead(eight_lines()))
        .reply(CreateBuyPlan, created())
        .reply(GetPlan, the_plan() if plan is None else plan)
        .reply(ListPlans, (a_summary(),))
        .reply(GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)))
        .reply(MarkListToBuy, marked())
        .reply(RecordPurchase, recorded())
    )


class Screens:
    def __init__(self, window: MainWindow) -> None:
        self.window = window
        self.list: ShoppingListWidget = window.widgets[SHOPPING_LIST_ID]  # type: ignore[assignment]
        self.plan: PlanWidget = window.widgets[PLAN_SCREEN]  # type: ignore[assignment]

    def text(self) -> str:
        return "\n".join([*self.titles(), *self.plan.texts()])

    def titles(self) -> list[str]:
        return [box.title() for box in self.plan.findChildren(QGroupBox)]


@pytest.fixture
def open_screens(qapp: QApplication) -> Iterator[Any]:
    windows: list[MainWindow] = []

    def build(mediator: FakeMediator, dispatcher: Any = None, **runtime: Any) -> Screens:
        context = ScreenContext(
            a_runtime(mediator=mediator, **runtime), ImmediateDispatcher() if dispatcher is None else dispatcher
        )
        window = MainWindow(default_screens(), context, tray_available=False)
        windows.append(window)
        return Screens(window)

    yield build
    for window in windows:
        screens = Screens(window)
        if screens.plan.dialog is not None:
            screens.plan.dialog.reject()
        window.allow_exit()
        window.close()
        window.deleteLater()
    qapp.processEvents()


def paste_and_plan(screens: Screens, deadline: str = "15/01/2027") -> None:
    screens.list.text_edit.setPlainText(EIGHT_LINES)
    screens.list.deadline_edit.setText(deadline)
    screens.list.plan_button.click()


def test_planning_eight_lines_with_a_deadline_shows_the_plan_screen_with_everything_the_issue_asks(
    open_screens: Any,
) -> None:
    plan = the_plan(
        deadline=date(2027, 1, 15),
        deadline_met=True,
        single_store=a_single_store(),
        cheapest_per_item=a_cheapest_per_item(),
    )
    mediator = a_working_mediator(plan)
    screens = open_screens(mediator)

    paste_and_plan(screens)

    assert screens.window.current_screen_id() == PLAN_SCREEN
    assert [type(request) for request in mediator.sent[:3]] == [ReadShoppingList, CreateBuyPlan, GetPlan]
    assert mediator.sent_of(ReadShoppingList)[0].content == EIGHT_LINES
    create = mediator.sent_of(CreateBuyPlan)[0]
    assert len(create.lines) == 8
    assert all(line.quantity == 3 for line in create.lines)
    assert create.deadline == date(2027, 1, 15)
    assert create.mode == "purchase"
    assert create.include_stale is False
    text = screens.text()
    assert any(title.startswith("Pedido 1:") and "Kabum" in title for title in screens.titles())
    assert any(title.startswith("Pedido 2:") and "Pichau" in title for title in screens.titles())
    assert "R$ 18.432,10" in text
    assert "R$ 410,00" in text
    assert "R$ 18.022,10" in text
    assert "Mais barato em uma loja só (Kabum): R$ 19.000,00; economia R$ 977,90 (5,1%)" in text
    assert "-R$ 50,00" in text
    assert "Prazo 15/01/2027: cumprido" in text
    assert "Dados de 20/12/2026 14:00" in text


def test_the_totals_are_labelled_pagar_agora_cashback_and_total_real(open_screens: Any) -> None:
    screens = open_screens(a_working_mediator())

    paste_and_plan(screens)

    assert "Pagar agora: R$ 18.432,10" in screens.plan.texts()
    assert "Cashback: R$ 410,00" in screens.plan.texts()
    assert "Total real: R$ 18.022,10" in screens.plan.texts()


def test_the_unverified_coupon_totals_are_shown_under_their_own_title(open_screens: Any) -> None:
    screens = open_screens(a_working_mediator())

    paste_and_plan(screens)

    assert "Se cupons não verificados funcionarem" in screens.titles()
    assert "Pagar agora: R$ 17.900,00" in screens.plan.texts()
    assert "Total real: R$ 17.490,00" in screens.plan.texts()


def test_a_late_deadline_lists_the_late_items(open_screens: Any) -> None:
    from tests.desktop_world import a_late_item

    plan = the_plan(deadline=date(2027, 1, 15), deadline_met=False, late_items=(a_late_item(),))
    screens = open_screens(a_working_mediator(plan))

    paste_and_plan(screens)

    assert "Prazo 15/01/2027: não cumprido" in screens.plan.texts()
    assert "SSD x2: chega em 20/01/2027 (5 dias de atraso)" in screens.plan.texts()


def test_planning_without_a_name_uses_the_default_name_from_the_clock(open_screens: Any) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator)

    paste_and_plan(screens, deadline="")

    create = mediator.sent_of(CreateBuyPlan)[0]
    assert create.list_name == "Lista 28/12/2026 14:30"
    assert create.deadline is None
    assert screens.list.name_edit.placeholderText() == "Lista 28/12/2026 14:30"


def test_a_typed_name_is_sent_trimmed_and_the_stale_box_sets_include_stale(open_screens: Any) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator)
    screens.list.name_edit.setText("  Upgrade do ateliê  ")
    screens.list.stale_check.setChecked(True)

    paste_and_plan(screens)

    create = mediator.sent_of(CreateBuyPlan)[0]
    assert create.list_name == "Upgrade do ateliê"
    assert create.include_stale is True


@pytest.mark.parametrize("deadline", ["31/02/2027", "2027-01-15", "15/01/27"])
def test_an_invalid_deadline_shows_the_message_and_sends_nothing(open_screens: Any, deadline: str) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator)

    paste_and_plan(screens, deadline=deadline)

    assert mediator.sent == []
    assert screens.list.error_label.text() == "Prazo inválido. Use dd/mm/aaaa."
    assert not screens.list.error_label.isHidden()
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID


def test_an_unexpected_exception_shows_the_pt_br_text_and_enables_planejar_again(
    open_screens: Any, caplog: pytest.LogCaptureFixture
) -> None:
    mediator = a_working_mediator().reply(ReadShoppingList, RuntimeError("secret internals"))
    screens = open_screens(mediator)

    with caplog.at_level(logging.ERROR, logger="cava.desktop"):
        paste_and_plan(screens)

    assert screens.list.error_label.text() == UNEXPECTED_ERROR
    assert not screens.list.error_label.isHidden()
    assert "secret internals" not in screens.list.error_label.text()
    assert "Traceback" not in screens.list.error_label.text()
    assert screens.list.plan_button.isEnabled()
    assert screens.list.status_label.text() == ""
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID
    assert any(record.exc_info and "secret internals" in str(record.exc_info[1]) for record in caplog.records)


def test_a_missing_handler_is_shown_as_the_unexpected_error(open_screens: Any) -> None:
    screens = open_screens(FakeMediator())

    paste_and_plan(screens)

    assert screens.list.error_label.text() == UNEXPECTED_ERROR
    assert screens.list.plan_button.isEnabled()


def test_unreadable_list_problems_are_shown_with_their_rows_and_no_plan_is_created(open_screens: Any) -> None:
    mediator = a_working_mediator().reply(
        ReadShoppingList, Err(UnreadableShoppingList(("linha 2: quantidade inválida", "linha 5: EAN inválido")))
    )
    screens = open_screens(mediator)

    paste_and_plan(screens)

    assert "linha 2" in screens.list.error_label.text()
    assert "linha 5" in screens.list.error_label.text()
    assert CreateBuyPlan not in [type(request) for request in mediator.sent]


def test_missing_shipping_fees_are_shown_in_pt_br(open_screens: Any) -> None:
    mediator = a_working_mediator().reply(CreateBuyPlan, Err(MissingShippingFees(("Pichau",))))
    screens = open_screens(mediator)

    paste_and_plan(screens)

    assert screens.list.error_label.text() == "Faltam fretes para: Pichau. Preencha o arquivo shipping-settings.json."


def test_planning_disabled_by_a_malformed_settings_file_sends_nothing(open_screens: Any) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator, planning_enabled=False)

    paste_and_plan(screens)

    assert mediator.sent == []
    assert screens.list.error_label.text() == FIX_SETTINGS


def test_a_file_is_read_as_bytes_and_used_instead_of_the_text(open_screens: Any, tmp_path: Path) -> None:
    content = b"\xef\xbb\xbf3; 7890000000000; ; ; ; ; no\n"
    path = tmp_path / "lista.csv"
    path.write_bytes(content)
    mediator = a_working_mediator()
    screens = open_screens(mediator)
    screens.list._choose_file = lambda parent: path

    screens.list.file_button.click()
    screens.list.plan_button.click()

    assert mediator.sent_of(ReadShoppingList)[0].content == content
    assert screens.list.file_label.text() == "Arquivo carregado: lista.csv"
    assert not screens.list.file_label.isHidden()


def test_typing_after_loading_a_file_goes_back_to_the_text(open_screens: Any, tmp_path: Path) -> None:
    path = tmp_path / "lista.csv"
    path.write_bytes(b"1; 7890000000000; ; ; ; ; no\n")
    mediator = a_working_mediator()
    screens = open_screens(mediator)
    screens.list.load_path(path)

    screens.list.text_edit.setPlainText(EIGHT_LINES)
    screens.list.plan_button.click()

    assert mediator.sent_of(ReadShoppingList)[0].content == EIGHT_LINES
    assert screens.list.file_label.isHidden()


def test_a_file_that_cannot_be_read_shows_the_message_and_sends_nothing(open_screens: Any, tmp_path: Path) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator)

    screens.list.load_path(tmp_path / "does-not-exist.csv")

    assert screens.list.error_label.text() == UNREADABLE_FILE
    assert mediator.sent == []


def test_cancelling_the_file_chooser_changes_nothing(open_screens: Any) -> None:
    screens = open_screens(a_working_mediator())
    screens.list._choose_file = lambda parent: None

    screens.list.file_button.click()

    assert screens.list.file_label.isHidden()
    assert screens.list.error_label.isHidden()


def test_before_any_plan_the_plan_screen_says_so(open_screens: Any) -> None:
    screens = open_screens(a_working_mediator())

    assert screens.plan.texts() == ["Nenhum plano aberto. Planeje uma lista na tela Lista de compras."]


def test_planning_runs_on_a_worker_with_the_button_disabled_and_a_planning_status(
    qapp: QApplication, open_screens: Any
) -> None:
    from cava.desktop.qt.qt_dispatcher import QtDispatcher

    gate = threading.Event()
    reading_thread: list[int] = []

    def read(request: Any) -> ShoppingListRead:
        reading_thread.append(threading.get_ident())
        gate.wait(5)
        return ShoppingListRead(eight_lines())

    dispatcher = QtDispatcher()
    mediator = a_working_mediator().reply(ReadShoppingList, read)
    screens = open_screens(mediator, dispatcher=dispatcher)

    paste_and_plan(screens)

    assert not screens.list.plan_button.isEnabled()
    assert screens.list.status_label.text() == PLANNING
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID
    screens.list.plan_button.setEnabled(True)
    screens.list.plan_button.click()
    gate.set()
    assert pump(qapp, lambda: "Pagar agora: R$ 18.432,10" in screens.plan.texts())
    assert screens.window.current_screen_id() == PLAN_SCREEN
    assert dispatcher.wait_for_done(5000)
    assert reading_thread[0] != threading.get_ident()
    assert len(mediator.sent_of(ReadShoppingList)) == 1
    assert screens.list.plan_button.isEnabled()
    assert screens.list.status_label.text() == ""
    assert screens.list.plan_button.text() == PLAN_BUTTON
    assert "Pagar agora: R$ 18.432,10" in screens.plan.texts()


def test_the_worker_error_path_returns_to_the_ui_with_the_pt_br_text(qapp: QApplication, open_screens: Any) -> None:
    from cava.desktop.qt.qt_dispatcher import QtDispatcher

    dispatcher = QtDispatcher()
    mediator = a_working_mediator().reply(CreateBuyPlan, RuntimeError("boom"))
    screens = open_screens(mediator, dispatcher=dispatcher)

    paste_and_plan(screens)

    assert pump(qapp, lambda: screens.list.error_label.text() == UNEXPECTED_ERROR)
    assert screens.list.plan_button.isEnabled()


def test_marking_order_1_bought_with_4230_shows_the_deviation_and_removes_its_button(open_screens: Any) -> None:
    status = a_status(
        (
            a_recorded_order_status(1, planned="4196.70", paid="4230.00", deviation="33.30", percent="0.79"),
            an_unrecorded_order_status(2, planned="3000.00"),
        )
    )
    mediator = a_working_mediator().reply(GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)), status)
    screens = open_screens(mediator)
    paste_and_plan(screens)
    assert sorted(screens.plan.mark_buttons) == [1, 2]
    assert screens.plan.mark_buttons[1].text() == MARK_BOUGHT

    screens.plan.mark_buttons[1].click()
    dialog = screens.plan.dialog
    assert isinstance(dialog, RecordPurchaseDialog)
    assert dialog.isVisible()
    dialog.amount_edit.setText("R$ 4.230,00")
    dialog.confirm_button.click()

    assert [type(request) for request in mediator.sent][-3:] == [MarkListToBuy, RecordPurchase, GetPurchaseStatus]
    record = mediator.sent_of(RecordPurchase)[0]
    assert record.order_number == 1
    assert record.amount_paid == Money.of("4230.00")
    assert record.plan_id == PLAN_ID
    assert not dialog.isVisible()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert "Comprado: R$ 4.230,00 (previsto R$ 4.196,70)" in screens.plan.texts()
    assert "Desvio: +R$ 33,30 (+0,8%)" in screens.plan.texts()
    assert sorted(screens.plan.mark_buttons) == [2]


def test_the_amount_can_be_typed_without_the_currency_sign(open_screens: Any) -> None:
    mediator = a_working_mediator().reply(
        GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)), a_status((a_recorded_order_status(1),))
    )
    screens = open_screens(mediator)
    paste_and_plan(screens)

    screens.plan.mark_buttons[1].click()
    screens.plan.dialog.amount_edit.setText("4.230,00")
    screens.plan.dialog.confirm_button.click()

    assert mediator.sent_of(RecordPurchase)[0].amount_paid == Money.of("4230.00")


@pytest.mark.parametrize("amount", ["", "abc", "0", "-5", "4230.50", "4,5x"])
def test_a_refused_amount_keeps_the_dialog_open_with_the_reason_and_sends_nothing(
    open_screens: Any, amount: str
) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator)
    paste_and_plan(screens)
    sent_before = len(mediator.sent)

    screens.plan.mark_buttons[1].click()
    dialog = screens.plan.dialog
    assert dialog is not None
    dialog.amount_edit.setText(amount)
    dialog.confirm_button.click()

    assert dialog.isVisible()
    assert not dialog.error_label.isHidden()
    assert dialog.error_label.text() == INVALID_AMOUNT
    assert len(mediator.sent) == sent_before


def test_a_refused_shipping_paid_keeps_the_dialog_open(open_screens: Any) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator)
    paste_and_plan(screens)
    sent_before = len(mediator.sent)

    screens.plan.mark_buttons[1].click()
    dialog = screens.plan.dialog
    dialog.amount_edit.setText("4.230,00")
    dialog.shipping_edit.setText("frete")
    dialog.confirm_button.click()

    assert dialog.isVisible()
    assert dialog.error_label.text() == INVALID_AMOUNT
    assert len(mediator.sent) == sent_before


def test_a_refused_dialog_can_be_corrected_and_confirmed(open_screens: Any) -> None:
    mediator = a_working_mediator().reply(
        GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)), a_status((a_recorded_order_status(1),))
    )
    screens = open_screens(mediator)
    paste_and_plan(screens)

    screens.plan.mark_buttons[1].click()
    dialog = screens.plan.dialog
    dialog.amount_edit.setText("oops")
    dialog.confirm_button.click()
    dialog.amount_edit.setText("4.230,00")
    dialog.confirm_button.click()

    assert len(mediator.sent_of(RecordPurchase)) == 1
    assert not dialog.isVisible()


def test_the_optional_shipping_and_tracking_are_sent_and_blank_tracking_is_none(open_screens: Any) -> None:
    mediator = a_working_mediator().reply(
        GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)), a_status((a_recorded_order_status(1),))
    )
    screens = open_screens(mediator)
    paste_and_plan(screens)

    screens.plan.mark_buttons[1].click()
    dialog = screens.plan.dialog
    dialog.amount_edit.setText("4.230,00")
    dialog.shipping_edit.setText("R$ 35,00")
    dialog.tracking_edit.setText("   ")
    dialog.confirm_button.click()

    record = mediator.sent_of(RecordPurchase)[0]
    assert record.shipping_paid == Money.of("35.00")
    assert record.tracking is None


def test_cancelling_the_record_dialog_sends_nothing(open_screens: Any) -> None:
    mediator = a_working_mediator()
    screens = open_screens(mediator)
    paste_and_plan(screens)
    sent_before = len(mediator.sent)

    screens.plan.mark_buttons[1].click()
    screens.plan.dialog.cancel_button.click()

    assert not screens.plan.dialog.isVisible()
    assert len(mediator.sent) == sent_before


def test_the_record_dialog_is_window_modal_and_does_not_block_with_a_nested_event_loop(open_screens: Any) -> None:
    from PySide6.QtCore import Qt

    screens = open_screens(a_working_mediator())
    paste_and_plan(screens)

    screens.plan.mark_buttons[1].click()

    assert screens.plan.dialog.windowModality() == Qt.WindowModality.WindowModal
    assert "Pedido 1" in screens.plan.dialog.heading_label.text()


def test_a_failing_record_shows_the_pt_br_message_on_the_plan_screen(open_screens: Any) -> None:
    from cava.core.purchasing.application.commands.record_purchase import OrderAlreadyRecorded

    mediator = a_working_mediator().reply(RecordPurchase, Err(OrderAlreadyRecorded(uuid4())))
    screens = open_screens(mediator)
    paste_and_plan(screens)

    screens.plan.mark_buttons[1].click()
    screens.plan.dialog.amount_edit.setText("4.230,00")
    screens.plan.dialog.confirm_button.click()

    assert screens.plan.texts()[0] == describe_error(OrderAlreadyRecorded(uuid4()))
    assert "Traceback" not in screens.plan.texts()[0]
    assert 1 in screens.plan.mark_buttons


def test_replan_and_dismiss_are_disabled_until_an_order_is_recorded(open_screens: Any) -> None:
    screens = open_screens(a_working_mediator())

    paste_and_plan(screens)

    assert screens.plan.replan_button is not None
    assert screens.plan.dismiss_button is not None
    assert not screens.plan.replan_button.isEnabled()
    assert not screens.plan.dismiss_button.isEnabled()


def recorded_status() -> Any:
    return a_status((a_recorded_order_status(1), an_unrecorded_order_status(2, planned="3000.00")))


def test_replanning_the_rest_shows_the_new_plan(open_screens: Any) -> None:
    newer = the_plan(plan_id=NEWER_PLAN_ID, name="Upgrade 2")
    replanned = RemainingReplanned(
        NEWER_PLAN_ID, LIST_ID, 1, 1, Money.zero(), Money.zero(), Money.zero(), None, True, True
    )
    mediator = (
        a_working_mediator()
        .reply(GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)), recorded_status())
        .reply(ReplanRemaining, replanned)
    )
    screens = open_screens(mediator)
    paste_and_plan(screens)
    screens.plan.mark_buttons[1].click()
    screens.plan.dialog.amount_edit.setText("4.230,00")
    screens.plan.dialog.confirm_button.click()
    assert screens.plan.replan_button is not None
    assert screens.plan.replan_button.isEnabled()
    mediator.reply(GetPlan, newer)

    screens.plan.replan_button.click()

    request = mediator.sent_of(ReplanRemaining)[0]
    assert request.shopping_list_id == LIST_ID
    assert request.include_stale is False
    assert any("Upgrade 2" in text for text in screens.plan.texts())


def test_dismissing_needs_a_reason_and_then_shows_the_list_as_dismissed_without_actions(open_screens: Any) -> None:
    dismissed_status = a_status(
        (a_recorded_order_status(1), an_unrecorded_order_status(2, planned="3000.00")),
        status="dismissed",
        dismissal_reason="Preço subiu",
    )
    dismissed = PurchaseListDismissed(LIST_ID, "Preço subiu", "victor", NOW)
    mediator = (
        a_working_mediator()
        .reply(GetPurchaseStatus, Err(PurchaseListNotMarked(LIST_ID)), recorded_status(), dismissed_status)
        .reply(DismissPurchaseList, dismissed)
    )
    screens = open_screens(mediator)
    paste_and_plan(screens)
    screens.plan.mark_buttons[1].click()
    screens.plan.dialog.amount_edit.setText("4.230,00")
    screens.plan.dialog.confirm_button.click()

    assert screens.plan.dismiss_button is not None
    screens.plan.dismiss_button.click()
    dialog = screens.plan.dialog
    assert isinstance(dialog, DismissDialog)
    dialog.reason_edit.setText("   ")
    dialog.confirm_button.click()
    assert dialog.isVisible()
    assert dialog.error_label.text() == "Informe o motivo."
    assert mediator.sent_of(DismissPurchaseList) == []

    dialog.reason_edit.setText("Preço subiu")
    dialog.confirm_button.click()

    assert mediator.sent_of(DismissPurchaseList)[0].reason == "Preço subiu"
    assert not dialog.isVisible()
    assert "Lista dispensada: Preço subiu" in screens.plan.texts()
    assert screens.plan.mark_buttons == {}
    assert screens.plan.replan_button is None
    assert screens.plan.dismiss_button is None


def test_an_earlier_plan_chosen_in_the_history_opens_read_only(open_screens: Any) -> None:
    older = the_plan(plan_id=NEWER_PLAN_ID, name="Antigo")
    summaries = (a_summary(PLAN_ID), a_summary(NEWER_PLAN_ID, name="Antigo"))
    mediator = a_working_mediator().reply(ListPlans, summaries)
    screens = open_screens(mediator)
    paste_and_plan(screens)
    combo = screens.plan.history_combo
    assert combo is not None
    assert combo.count() == 2
    mediator.reply(GetPlan, older)

    combo.activated.emit(1)

    assert mediator.sent_of(GetPlan)[-1].buy_plan_id == NEWER_PLAN_ID


def test_a_plan_that_is_not_the_latest_has_no_buy_or_replan_buttons_and_a_note(open_screens: Any) -> None:
    status = a_status((an_unrecorded_order_status(1, planned="4196.70"),), plan_id=NEWER_PLAN_ID)
    mediator = a_working_mediator().reply(GetPurchaseStatus, status)
    screens = open_screens(mediator)

    paste_and_plan(screens)

    assert screens.plan.mark_buttons == {}
    assert screens.plan.replan_button is None
    assert "Há um plano mais novo para esta lista." in screens.plan.texts()


def test_reopening_the_plan_screen_after_navigating_away_keeps_the_plan(open_screens: Any) -> None:
    screens = open_screens(a_working_mediator())
    paste_and_plan(screens)

    screens.window.sidebar.setCurrentRow(0)
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID
    screens.window.sidebar.setCurrentRow(1)

    assert "Pagar agora: R$ 18.432,10" in screens.plan.texts()


class ControlledDispatcher:
    """Queues the work; the test decides when each piece runs (on the calling thread)."""

    def __init__(self) -> None:
        self.queue: list[tuple[Any, Any]] = []

    def run_in_background(self, work: Any, on_done: Any) -> None:
        self.queue.append((work, on_done))

    def run_next(self) -> None:
        work, on_done = self.queue.pop(0)
        on_done(work())


def test_the_plan_screen_opens_only_after_the_plan_was_loaded_by_the_dispatcher(open_screens: Any) -> None:
    dispatcher = ControlledDispatcher()
    screens = open_screens(a_working_mediator(), dispatcher)
    paste_and_plan(screens)
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID

    dispatcher.run_next()

    assert len(dispatcher.queue) == 1
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID
    assert any(text.startswith("Nenhum plano aberto.") for text in screens.plan.texts())

    dispatcher.run_next()

    assert dispatcher.queue == []
    assert screens.window.current_screen_id() == PLAN_SCREEN
    assert "Pagar agora: R$ 18.432,10" in screens.plan.texts()


def test_the_plan_screen_does_not_open_when_planning_fails(open_screens: Any) -> None:
    mediator = a_working_mediator().reply(CreateBuyPlan, Err(MissingShippingFees(("Kabum",))))
    dispatcher = ControlledDispatcher()
    screens = open_screens(mediator, dispatcher)
    paste_and_plan(screens)

    dispatcher.run_next()

    assert dispatcher.queue == []
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID


def test_planning_again_navigates_again_after_the_user_went_back_to_the_list(open_screens: Any) -> None:
    dispatcher = ControlledDispatcher()
    mediator = a_working_mediator().reply(GetPlan, the_plan(), the_plan(plan_id=NEWER_PLAN_ID))
    screens = open_screens(mediator, dispatcher)
    paste_and_plan(screens)
    dispatcher.run_next()
    dispatcher.run_next()
    assert screens.window.current_screen_id() == PLAN_SCREEN

    screens.window.sidebar.setCurrentRow(0)
    paste_and_plan(screens)
    dispatcher.run_next()
    assert screens.window.current_screen_id() == SHOPPING_LIST_ID
    dispatcher.run_next()

    assert screens.window.current_screen_id() == PLAN_SCREEN


@pytest.fixture
def window_for(qapp: QApplication) -> Iterator[Any]:
    from dataclasses import replace

    from cava.desktop.qt.screens import SETTINGS_ID

    windows: list[MainWindow] = []

    def build(include_settings: bool = False, runtime_changes: dict[str, Any] | None = None) -> tuple[MainWindow, Any]:
        runtime = replace(a_runtime(mediator=a_working_mediator()), **(runtime_changes or {}))
        context = ScreenContext(runtime, ImmediateDispatcher())
        window = MainWindow(default_screens(include_settings), context, tray_available=False)
        windows.append(window)
        assert SETTINGS_ID == "settings"
        return window, context

    yield build
    for window in windows:
        screens = Screens(window)
        if screens.plan.dialog is not None:
            screens.plan.dialog.reject()
        window.allow_exit()
        window.close()
        window.deleteLater()
    qapp.processEvents()


def test_default_screens_add_the_settings_screen_only_when_asked() -> None:
    assert [screen.id for screen in default_screens()] == ["shopping-list", "plan", "review-queue", "sources"]
    assert [screen.id for screen in default_screens(False)] == ["shopping-list", "plan", "review-queue", "sources"]
    with_settings = default_screens(True)
    assert [(screen.id, screen.title) for screen in with_settings] == [
        ("shopping-list", "Lista de compras"),
        ("plan", "Plano de compras"),
        ("review-queue", "Fila de revisão"),
        ("sources", "Fontes"),
        ("settings", "Configurações"),
    ]


def test_without_a_gateway_the_context_has_no_settings_view_model(window_for: Any) -> None:
    _window, context = window_for()

    assert context.settings is None


def test_with_a_gateway_the_context_builds_the_settings_view_model_and_the_screen_loads(window_for: Any) -> None:
    from cava.desktop.qt.settings_widget import SettingsWidget
    from tests.unit.desktop.test_settings_view_model import FakeGateway, an_overview

    gateway = FakeGateway(an_overview(cep=""))

    window, context = window_for(True, {"settings": gateway})

    assert context.settings is not None
    assert context.settings.browser is None
    widget = window.widgets["settings"]
    assert isinstance(widget, SettingsWidget)
    assert gateway.loads == 1
    assert not widget.cep_prompt.isHidden()


def test_a_browser_installer_gives_the_settings_view_model_a_browser_view_model(window_for: Any) -> None:
    from tests.unit.desktop.test_browser_setup_view_model import FakeInstaller
    from tests.unit.desktop.test_settings_view_model import FakeGateway

    _window, context = window_for(True, {"settings": FakeGateway(), "browser": FakeInstaller()})

    assert context.settings is not None
    assert context.settings.browser is not None
    assert context.settings.browser.state == "pending"


def test_the_notice_and_its_button_show_after_a_plan_made_without_the_workshop_cep(window_for: Any) -> None:
    from tests.unit.desktop.test_settings_view_model import FakeGateway

    window, _context = window_for(True, {"settings": FakeGateway(), "workshop_cep_missing": True})
    screens = Screens(window)
    assert screens.list.notice_label.isHidden()
    assert screens.list.settings_button.isHidden()

    paste_and_plan(screens)

    assert not screens.list.notice_label.isHidden()
    assert screens.list.notice_label.text() == (
        "Preencha o CEP da oficina em Configurações para cotar o frete. "
        "Enquanto isso, valem a regra ou a estimativa de cada fonte."
    )
    assert not screens.list.settings_button.isHidden()
    assert screens.list.settings_button.text() == "Abrir Configurações"


def test_the_open_settings_button_navigates_to_the_settings_screen(window_for: Any) -> None:
    from tests.unit.desktop.test_settings_view_model import FakeGateway

    window, _context = window_for(True, {"settings": FakeGateway(), "workshop_cep_missing": True})
    screens = Screens(window)
    paste_and_plan(screens)
    window.show_screen(SHOPPING_LIST_ID)

    screens.list.settings_button.click()

    assert window.current_screen_id() == "settings"


def test_no_notice_when_the_cep_is_set(window_for: Any) -> None:
    window, _context = window_for(False)
    screens = Screens(window)

    paste_and_plan(screens)

    assert screens.list.notice_label.isHidden()
    assert screens.list.settings_button.isHidden()


def test_a_list_widget_without_a_settings_callback_never_shows_the_button(qapp: QApplication) -> None:
    from cava.desktop.shopping_list_view_model import ShoppingListViewModel

    model = ShoppingListViewModel(a_working_mediator(), ImmediateDispatcher(), a_runtime().clock, True, True)
    widget = ShoppingListWidget(model)
    model.text = EIGHT_LINES

    model.plan()

    assert not widget.notice_label.isHidden()
    assert widget.settings_button.isHidden()


def test_review_queue_and_sources_are_the_last_two_screens_with_unique_ids() -> None:
    from cava.desktop.qt.screens import REVIEW_ID, SOURCES_ID

    ids = [screen.id for screen in default_screens()]

    assert ids[-2:] == [REVIEW_ID, SOURCES_ID] == ["review-queue", "sources"]
    assert len(set(ids)) == len(ids)
    assert [screen.title for screen in default_screens()][-2:] == ["Fila de revisão", "Fontes"]


def test_the_window_creates_the_review_and_sources_widgets_without_sending_any_request(
    open_screens: Any,
) -> None:
    from cava.desktop.qt.review_widget import ReviewWidget
    from cava.desktop.qt.screens import REVIEW_ID, SOURCES_ID
    from cava.desktop.qt.sources_widget import SourcesWidget

    mediator = FakeMediator()

    screens = open_screens(mediator)

    assert isinstance(screens.window.widgets[REVIEW_ID], ReviewWidget)
    assert isinstance(screens.window.widgets[SOURCES_ID], SourcesWidget)
    assert mediator.sent == []


def test_opening_the_review_screen_and_the_sources_screen_loads_them_then(
    open_screens: Any, qapp: QApplication
) -> None:
    from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
    from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
    from cava.core.discounts.application.queries.list_coupons import ListCoupons
    from cava.core.identification.application.queries.list_review_items import ListReviewItems
    from cava.desktop.qt.screens import REVIEW_ID, SOURCES_ID

    mediator = (
        FakeMediator()
        .reply(ListReviewItems, ())
        .reply(ListSourcesHealth, ())
        .reply(ListCoupons, ())
        .reply(ListCashbackRules, ())
    )
    screens = open_screens(mediator)
    screens.window.show()
    qapp.processEvents()
    assert mediator.sent == []

    screens.window.show_screen(REVIEW_ID)
    qapp.processEvents()
    assert mediator.sent_of(ListReviewItems) != []
    assert mediator.sent_of(ListCoupons) == []

    screens.window.show_screen(SOURCES_ID)
    qapp.processEvents()
    assert mediator.sent_of(ListCoupons) != []
    assert mediator.sent_of(ListCashbackRules) != []


def test_the_sources_screen_gets_the_runtime_browser_launcher(open_screens: Any) -> None:
    from cava.desktop.qt.screens import SOURCES_ID
    from tests.desktop_review_world import FakeLauncher

    screens = open_screens(FakeMediator(), browser_launcher=FakeLauncher())

    sources = screens.window.widgets[SOURCES_ID]
    assert sources.sources_tab._vm.can_open_browser is True


def test_without_a_launcher_the_runtime_still_builds_the_sources_screen(open_screens: Any) -> None:
    from cava.desktop.qt.screens import SOURCES_ID

    screens = open_screens(FakeMediator())

    assert screens.window.widgets[SOURCES_ID].sources_tab._vm.can_open_browser is False
