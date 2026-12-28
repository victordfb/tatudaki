import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication, QWidget

from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.collection.application.commands.collect_offers import CollectOffers
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.discounts.application.commands.add_cashback_rule import AddCashbackRule, RuleAdded
from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.set_cashback_enabled import CashbackSwitched, SetCashbackEnabled
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
from cava.core.discounts.application.queries.list_coupons import ListCoupons
from cava.core.identification.application.commands.answer_review_item import AnswerReviewItem
from cava.core.identification.application.commands.identify_product import IdentifyProduct
from cava.core.identification.application.queries.list_review_items import ListReviewItems
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.shared_kernel.result import Err
from cava.desktop.browser_launcher import BrowserOpenFailed
from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import ACCESSORY_HINT, NO_REVIEW_ITEMS
from cava.desktop.qt.review_widget import ReviewWidget
from cava.desktop.qt.sources_widget import SourcesWidget
from cava.desktop.review_queue_view_model import ReviewQueueViewModel
from cava.desktop.sources_view_model import SourcesViewModel
from tests.desktop_review_world import (
    ITEM_1,
    ITEM_2,
    P1,
    FakeLauncher,
    ManualDispatcher,
    a_blocked_source,
    a_candidate,
    a_coupon,
    a_monitoring_run,
    a_review_item,
    a_rule,
    a_source,
    a_source_run,
    collected,
)
from tests.desktop_world import FakeMediator

ML = "mercado-livre"
HEALTHY_ML = a_source(ML, "Mercado Livre", "healthy")


@pytest.fixture
def shown(qapp: QApplication) -> Iterator[Callable[[QWidget], QWidget]]:
    widgets: list[QWidget] = []

    def show(widget: QWidget) -> QWidget:
        widgets.append(widget)
        widget.show()
        qapp.processEvents()
        return widget

    yield show
    for widget in widgets:
        widget.close()
        widget.deleteLater()
    qapp.processEvents()


def cell(table: Any, row: int, column: int) -> str:
    item = table.item(row, column)
    assert item is not None
    return str(item.text())


def an_item(title: str = "MLB123", item_id: Any = ITEM_1, **kwargs: Any) -> Any:
    return a_review_item(title, item_id, candidates=(a_candidate(name="P1", product_id=P1),), **kwargs)


def review_mediator(*queues: tuple[Any, ...]) -> FakeMediator:
    return (
        FakeMediator()
        .reply(ListReviewItems, *queues)
        .reply(ListSourcesHealth, (a_source(ML, "Mercado Livre"),))
        .reply(AnswerReviewItem, object())
    )


class Confirmations:
    def __init__(self, answer: bool = True) -> None:
        self.answer = answer
        self.texts: list[str] = []

    def __call__(self, parent: QWidget, text: str) -> bool:
        self.texts.append(text)
        return self.answer


def review_widget(
    mediator: FakeMediator,
    confirm: Confirmations | None = None,
    opened: list[str] | None = None,
    dispatcher: Any = None,
) -> ReviewWidget:
    view_model = ReviewQueueViewModel(mediator, ImmediateDispatcher() if dispatcher is None else dispatcher)
    sink = [] if opened is None else opened
    return ReviewWidget(view_model, confirm=Confirmations() if confirm is None else confirm, open_url=sink.append)


def button_texts(widget: ReviewWidget) -> list[str]:
    return [button.text() for button in widget.answer_buttons]


def test_the_review_widget_sends_nothing_at_construction(qapp: QApplication) -> None:
    mediator = review_mediator((an_item(),))

    review_widget(mediator)

    assert mediator.sent == []


def test_the_hint_above_the_list_is_the_fixed_accessory_warning(qapp: QApplication) -> None:
    widget = review_widget(review_mediator(()))

    assert widget.hint_label.text() == ACCESSORY_HINT
    assert "acessório" in widget.hint_label.text()


def test_showing_the_review_widget_loads_the_queue_once(shown: Any) -> None:
    mediator = review_mediator((an_item("A", ITEM_1), an_item("B", ITEM_2)))
    widget = review_widget(mediator)

    shown(widget)

    assert mediator.sent_types() == [ListReviewItems, ListSourcesHealth]
    assert [widget.list_widget.item(i).text() for i in range(widget.list_widget.count())] == [
        "A — Mercado Livre",
        "B — Mercado Livre",
    ]
    assert widget.list_widget.currentRow() == 0


def test_the_detail_shows_title_source_time_codes_and_candidates(shown: Any) -> None:
    item = an_item(gtin="7891234567895", brand="WD", model="SN770")
    widget = review_widget(review_mediator((item,)))

    shown(widget)

    detail = widget.detail_label.text()
    assert "MLB123" in detail
    assert "Mercado Livre" in detail
    assert "28/12/2026 09:00" in detail
    assert "EAN 7891234567895; Marca WD; Modelo SN770" in detail
    assert "P1 — por EAN" in widget.candidates_label.text()


def test_the_answer_buttons_are_one_per_candidate_then_none_new_and_ignore(shown: Any) -> None:
    widget = review_widget(review_mediator((an_item(),)))

    shown(widget)

    assert button_texts(widget) == ["Mesmo produto que P1", "Nenhum destes", "Produto novo", "Ignorar anúncio"]


def test_an_item_without_candidates_offers_only_new_and_ignore(shown: Any) -> None:
    widget = review_widget(review_mediator((a_review_item("MLB555", candidates=()),)))

    shown(widget)

    assert button_texts(widget) == ["Produto novo", "Ignorar anúncio"]
    assert "Nenhum produto parecido." in widget.candidates_label.text()


def test_a_confirmed_answer_sends_it_and_leaves_the_queue(shown: Any) -> None:
    mediator = review_mediator((an_item(),), ())
    confirm = Confirmations(True)
    widget = review_widget(mediator, confirm)
    shown(widget)
    mediator.sent.clear()

    widget.answer_buttons[0].click()

    assert mediator.sent == [AnswerReviewItem(ITEM_1, "same", P1), ListReviewItems()]
    assert widget.list_widget.count() == 0
    assert widget.status_label.text() == "MLB123 vinculado a P1"
    assert widget.answer_buttons == []


def test_the_confirmation_says_the_answer_is_remembered_until_the_codes_change(shown: Any) -> None:
    confirm = Confirmations(True)
    widget = review_widget(review_mediator((an_item(),), ()), confirm)
    shown(widget)

    widget.answer_buttons[2].click()

    assert len(confirm.texts) == 1
    assert "até os códigos do anúncio mudarem" in confirm.texts[0]
    assert "Produto novo" in confirm.texts[0]


def test_a_declined_confirmation_sends_nothing(shown: Any) -> None:
    mediator = review_mediator((an_item(),))
    confirm = Confirmations(False)
    widget = review_widget(mediator, confirm)
    shown(widget)
    mediator.sent.clear()

    for button in list(widget.answer_buttons):
        button.click()

    assert len(confirm.texts) == 4
    assert mediator.sent == []
    assert widget.list_widget.count() == 1


def test_a_stale_answer_shows_the_message_and_the_new_queue(shown: Any) -> None:
    from cava.core.identification.application.commands.answer_review_item import ReviewItemOutdated

    mediator = review_mediator((an_item(),), (an_item(),))
    mediator.reply(AnswerReviewItem, Err(ReviewItemOutdated(ITEM_1)))
    widget = review_widget(mediator)
    shown(widget)

    widget.answer_buttons[0].click()

    assert widget.status_label.text() == "Os códigos do anúncio mudaram; a pergunta foi atualizada."
    assert len(mediator.sent_of(ListReviewItems)) == 2


def test_an_empty_queue_says_there_is_nothing_to_review(shown: Any) -> None:
    widget = review_widget(review_mediator(()))

    shown(widget)

    assert widget.status_label.text() == NO_REVIEW_ITEMS
    assert widget.answer_buttons == []
    assert widget.detail_label.isHidden()


def test_a_failed_read_keeps_the_rows_and_shows_a_pt_br_message(shown: Any) -> None:
    mediator = review_mediator((an_item(),))
    widget = review_widget(mediator)
    shown(widget)
    mediator.reply(ListReviewItems, RuntimeError("boom"))

    widget.refresh_button.click()

    assert widget.list_widget.count() == 1
    assert "inesperado" in widget.status_label.text()
    assert "boom" not in widget.status_label.text()


def test_atualizar_reads_the_queue_again(shown: Any) -> None:
    mediator = review_mediator((an_item(),))
    widget = review_widget(mediator)
    shown(widget)

    widget.refresh_button.click()

    assert len(mediator.sent_of(ListReviewItems)) == 2


def test_selecting_another_row_shows_its_detail_and_buttons(shown: Any) -> None:
    items = (an_item("A", ITEM_1), a_review_item("B", ITEM_2, candidates=()))
    widget = review_widget(review_mediator(items))
    shown(widget)

    widget.list_widget.setCurrentRow(1)

    assert "B" in widget.detail_label.text()
    assert button_texts(widget) == ["Produto novo", "Ignorar anúncio"]


def test_the_buttons_are_disabled_while_an_answer_is_in_flight(shown: Any) -> None:
    dispatcher = ManualDispatcher()
    mediator = review_mediator((an_item(),), ())
    widget = review_widget(mediator, dispatcher=dispatcher)
    shown(widget)
    dispatcher.finish_all()

    widget.answer_buttons[2].click()

    assert all(not button.isEnabled() for button in widget.answer_buttons)
    dispatcher.finish_all()
    assert widget.list_widget.count() == 0


def test_open_listing_hands_an_https_address_to_the_system_browser(shown: Any) -> None:
    opened: list[str] = []
    widget = review_widget(review_mediator((an_item(url="https://example.test/MLB123"),)), opened=opened)
    shown(widget)

    widget.open_listing_button.click()

    assert opened == ["https://example.test/MLB123"]


@pytest.mark.parametrize("url", ["file:///etc/passwd", "javascript:alert(1)", "ftp://x/y", "calc.exe", ""])
def test_open_listing_ignores_and_logs_anything_but_http_and_https(
    shown: Any, url: str, caplog: pytest.LogCaptureFixture
) -> None:
    opened: list[str] = []
    widget = review_widget(review_mediator((an_item(url=url),)), opened=opened)
    shown(widget)

    with caplog.at_level(logging.WARNING, logger="cava.desktop"):
        widget.open_listing_button.click()

    assert opened == []
    assert any("not http or https" in record.getMessage() for record in caplog.records)


def test_a_plain_http_address_is_allowed(shown: Any) -> None:
    opened: list[str] = []
    widget = review_widget(review_mediator((an_item(url="http://example.test/x"),)), opened=opened)
    shown(widget)

    widget.open_listing_button.click()

    assert opened == ["http://example.test/x"]


def sources_widget(
    mediator: FakeMediator, launcher: Any = None, dispatcher: Any = None, operator: str = "victor"
) -> SourcesWidget:
    dispatch = ImmediateDispatcher() if dispatcher is None else dispatcher
    return SourcesWidget(
        SourcesViewModel(mediator, dispatch, launcher),
        CouponsViewModel(mediator, dispatch, operator),
        CashbackViewModel(mediator, dispatch),
    )


def sources_mediator(*health: Any) -> FakeMediator:
    mediator = FakeMediator()
    mediator.reply(ListSourcesHealth, *(health or ((a_source("kabum", "Kabum"), a_source("pichau", "Pichau")),)))
    mediator.reply(ListCoupons, ())
    mediator.reply(ListCashbackRules, ())
    mediator.reply(ListMonitoringRuns, ())
    mediator.reply(ListSearchTexts, ("ryzen",))
    mediator.reply(IdentifyProduct, object())
    mediator.reply(ReconcileConnectorAlerts, object())
    return mediator


def test_the_sources_widget_sends_nothing_at_construction(qapp: QApplication) -> None:
    mediator = sources_mediator()

    sources_widget(mediator)

    assert mediator.sent == []


def test_the_three_tabs_are_fontes_cupons_and_cashback(qapp: QApplication) -> None:
    widget = sources_widget(sources_mediator())

    assert [widget.tabs.tabText(i) for i in range(widget.tabs.count())] == ["Fontes", "Cupons", "Cashback"]


def test_showing_the_screen_reads_sources_coupons_and_rules(shown: Any) -> None:
    mediator = sources_mediator()

    shown(sources_widget(mediator))

    assert len(mediator.sent_of(ListCoupons)) == 1
    assert len(mediator.sent_of(ListCashbackRules)) == 1
    assert len(mediator.sent_of(ListSourcesHealth)) == 3


def test_each_source_row_shows_its_health_buttons_and_no_message_yet(shown: Any) -> None:
    widget = sources_widget(sources_mediator((a_blocked_source(), a_source("kabum", "Kabum"))))

    shown(widget)
    tab = widget.sources_tab

    assert set(tab.run_buttons) == {ML, "kabum"}
    assert "Mercado Livre: Bloqueado" in tab.row_labels[ML].text()
    assert "precisa de verificação humana" in tab.row_labels[ML].text()
    assert "ofertas antigas fora dos planos" in tab.row_labels[ML].text()
    assert tab.run_buttons[ML].text() == "Executar agora"
    assert tab.open_buttons[ML].text() == "Abrir navegador"
    assert tab.message_labels[ML].text() == ""


def test_the_last_error_and_the_never_read_source_are_shown(shown: Any) -> None:
    failing = a_source("kabum", "Kabum", "failing", "run_failed", "TimeoutError while searching")
    never = a_source("pichau", "Pichau", None, None, None, since=None, checked_at=None, results=None)
    widget = sources_widget(sources_mediator((failing, never)))

    shown(widget)
    labels = widget.sources_tab.row_labels

    assert "Último erro: TimeoutError while searching" in labels["kabum"].text()
    assert "Pichau: Ainda não lida" in labels["pichau"].text()
    assert "Última leitura" not in labels["pichau"].text()


def test_no_registered_source_says_so(shown: Any) -> None:
    widget = sources_widget(sources_mediator(()))

    shown(widget)

    assert widget.sources_tab.status_label.text() == "Nenhuma fonte registrada."


def test_a_failed_health_read_shows_a_pt_br_message(shown: Any) -> None:
    mediator = sources_mediator()
    mediator.reply(ListSourcesHealth, RuntimeError("boom"))

    widget = sources_widget(mediator)
    shown(widget)

    assert "inesperado" in widget.sources_tab.status_label.text()


def test_executar_agora_runs_the_source_and_shows_the_outcome(shown: Any) -> None:
    mediator = sources_mediator((a_blocked_source(),), (HEALTHY_ML,))
    mediator.reply(CollectOffers, collected(a_source_run(ML, snapshots=42)))
    widget = sources_widget(mediator)
    shown(widget)
    mediator.sent.clear()

    widget.sources_tab.run_buttons[ML].click()

    assert mediator.sent_of(CollectOffers) == [CollectOffers(searches=("ryzen",), sources=(ML,))]
    assert widget.sources_tab.message_labels[ML].text() == "Concluída: 42 preços lidos. Saudável"
    assert "Mercado Livre: Saudável" in widget.sources_tab.row_labels[ML].text()


def test_while_a_run_is_going_the_buttons_are_disabled_and_the_row_says_so(shown: Any) -> None:
    dispatcher = ManualDispatcher()
    mediator = sources_mediator((a_blocked_source(),), (HEALTHY_ML,))
    mediator.reply(CollectOffers, collected(a_source_run(ML)))
    widget = sources_widget(mediator, FakeLauncher(), dispatcher)
    shown(widget)
    dispatcher.finish_all()

    widget.sources_tab.run_buttons[ML].click()

    tab = widget.sources_tab
    assert tab.message_labels[ML].text() == "Executando..."
    assert not tab.run_buttons[ML].isEnabled()
    assert not tab.open_buttons[ML].isEnabled()
    dispatcher.finish_all()
    assert tab.run_buttons[ML].isEnabled()
    assert tab.message_labels[ML].text().startswith("Concluída")


def test_abrir_navegador_calls_the_launcher_once_and_says_what_to_do(shown: Any) -> None:
    launcher = FakeLauncher()
    widget = sources_widget(sources_mediator((a_blocked_source(),)), launcher)
    shown(widget)

    widget.sources_tab.open_buttons[ML].click()

    assert launcher.opened == [ML]
    assert widget.sources_tab.message_labels[ML].text().startswith("Navegador aberto no perfil de Mercado Livre.")


def test_a_launcher_failure_is_shown_in_pt_br(shown: Any) -> None:
    launcher = FakeLauncher(Err(BrowserOpenFailed("no chromium")))
    widget = sources_widget(sources_mediator((a_blocked_source(),)), launcher)
    shown(widget)

    widget.sources_tab.open_buttons[ML].click()

    text = widget.sources_tab.message_labels[ML].text()
    assert text.startswith("Não foi possível abrir o navegador")
    assert "no chromium" not in text


def test_without_a_launcher_the_open_button_is_disabled(shown: Any) -> None:
    widget = sources_widget(sources_mediator((a_blocked_source(),)))

    shown(widget)

    assert not widget.sources_tab.open_buttons[ML].isEnabled()
    assert widget.sources_tab.run_buttons[ML].isEnabled()


def test_a_run_is_refused_while_the_browser_is_open(shown: Any) -> None:
    mediator = sources_mediator((a_blocked_source(),))
    widget = sources_widget(mediator, FakeLauncher(open_now=True))
    shown(widget)
    mediator.sent.clear()

    widget.sources_tab.run_buttons[ML].click()

    assert mediator.sent == []
    assert widget.sources_tab.message_labels[ML].text() == "Feche o navegador desta fonte antes de executar."


def test_a_run_is_refused_while_a_monitoring_run_is_going(shown: Any) -> None:
    mediator = sources_mediator((a_blocked_source(),))
    mediator.reply(ListMonitoringRuns, (a_monitoring_run("running"),))
    widget = sources_widget(mediator)
    shown(widget)

    widget.sources_tab.run_buttons[ML].click()

    assert not mediator.sent_of(CollectOffers)
    assert "rodada de monitoramento" in widget.sources_tab.message_labels[ML].text()


def test_atualizar_on_the_sources_tab_reads_the_health_again(shown: Any) -> None:
    mediator = sources_mediator()
    widget = sources_widget(mediator)
    shown(widget)
    before = len(mediator.sent_of(ListSourcesHealth))

    widget.sources_tab.refresh_button.click()

    assert len(mediator.sent_of(ListSourcesHealth)) == before + 1


def test_the_coupon_table_lists_every_coupon_with_its_columns(shown: Any) -> None:
    mediator = sources_mediator()
    mediator.reply(ListCoupons, (a_coupon("VERAO10"), a_coupon("FRETE", kind="free_shipping", percent=None, cap=None)))
    widget = sources_widget(mediator)

    shown(widget)
    table = widget.coupons_tab.table

    assert table.rowCount() == 2
    assert [cell(table, 0, c) for c in range(7)] == [
        "Kabum",
        "a própria loja",
        "VERAO10",
        "10% (teto R$ 50,00)",
        "sem validade",
        "Não verificado",
        "Manual",
    ]
    assert cell(table, 1, 3) == "Frete grátis"


def test_the_coupon_source_choices_come_from_the_registered_sources(shown: Any) -> None:
    widget = sources_widget(sources_mediator())

    shown(widget)

    combo = widget.coupons_tab.source_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["Kabum", "Pichau"]


def test_the_coupon_form_sends_add_coupon_with_the_operator(shown: Any) -> None:
    mediator = sources_mediator()
    mediator.reply(AddCoupon, ITEM_1)
    widget = sources_widget(mediator, operator="ana")
    shown(widget)
    tab = widget.coupons_tab
    tab.code_edit.setText(" verao10 ")
    tab.value_edit.setText("10")
    tab.cap_edit.setText("50,00")
    tab.expires_edit.setText("31/12/2026")

    tab.add_button.click()

    [command] = mediator.sent_of(AddCoupon)
    assert (command.source, command.code, command.recorded_by) == ("Kabum", "verao10", "ana")
    assert command.discount_kind == "percent"
    assert tab.status_label.text() == "Cupom adicionado."


def test_an_invalid_coupon_form_sends_nothing_and_shows_the_error(shown: Any) -> None:
    mediator = sources_mediator()
    widget = sources_widget(mediator)
    shown(widget)
    tab = widget.coupons_tab
    tab.code_edit.setText("X")
    tab.value_edit.setText("150")

    tab.add_button.click()

    assert not mediator.sent_of(AddCoupon)
    assert "entre 0 e 100" in tab.error_label.text()
    assert not tab.error_label.isHidden()


def test_funcionou_no_checkout_verifies_the_selected_coupon(shown: Any) -> None:
    coupon = a_coupon("VERAO10")
    mediator = sources_mediator()
    mediator.reply(ListCoupons, (coupon,))
    mediator.reply(VerifyCoupon, object())
    widget = sources_widget(mediator)
    shown(widget)
    widget.coupons_tab.table.selectRow(0)

    widget.coupons_tab.worked_button.click()

    assert mediator.sent_of(VerifyCoupon) == [VerifyCoupon(coupon.coupon_id, "victor")]


def test_nao_funcionou_marks_the_selected_coupon_failed_with_the_note(shown: Any) -> None:
    coupon = a_coupon("VERAO10")
    mediator = sources_mediator()
    mediator.reply(ListCoupons, (coupon,))
    mediator.reply(MarkCouponFailed, None)
    widget = sources_widget(mediator)
    shown(widget)
    widget.coupons_tab.table.selectRow(0)
    widget.coupons_tab.note_edit.setText("não aplicou")

    widget.coupons_tab.failed_button.click()

    assert mediator.sent_of(MarkCouponFailed) == [MarkCouponFailed(coupon.coupon_id, "victor", "não aplicou")]


def test_verifying_with_nothing_selected_sends_nothing(shown: Any) -> None:
    mediator = sources_mediator()
    mediator.reply(ListCoupons, (a_coupon(),))
    widget = sources_widget(mediator)
    shown(widget)
    widget.coupons_tab.table.clearSelection()
    widget.coupons_tab.table.setCurrentCell(-1, -1)

    widget.coupons_tab.worked_button.click()
    widget.coupons_tab.failed_button.click()

    assert not mediator.sent_of(VerifyCoupon)
    assert not mediator.sent_of(MarkCouponFailed)


def test_the_cashback_table_lists_the_rules(shown: Any) -> None:
    mediator = sources_mediator()
    mediator.reply(ListCashbackRules, (a_rule(), a_rule("Pichau", "Loja", "source_program", enabled=False)))
    widget = sources_widget(mediator)

    shown(widget)
    table = widget.cashback_tab.table

    assert table.rowCount() == 2
    assert cell(table, 0, 0) == "Kabum / Méliuz"
    assert cell(table, 0, 1) == "Portal"
    assert cell(table, 0, 2) == "3,5% (teto R$ 40,00, mínimo R$ 100,00, até 31/01/2027)"
    assert cell(table, 0, 3) == "Ativo"
    assert cell(table, 1, 1) == "Programa da loja"
    assert cell(table, 1, 3) == "Desligado"


def test_the_cashback_tab_says_the_switch_applies_to_every_source(shown: Any) -> None:
    widget = sources_widget(sources_mediator())

    shown(widget)

    labels = [label.text() for label in widget.cashback_tab.findChildren(type(widget.cashback_tab.status_label))]
    assert "Ligar ou desligar um provedor vale para todas as fontes." in labels


def test_the_cashback_form_sends_add_cashback_rule(shown: Any) -> None:
    mediator = sources_mediator()
    mediator.reply(AddCashbackRule, RuleAdded(1))
    widget = sources_widget(mediator)
    shown(widget)
    tab = widget.cashback_tab
    tab.provider_edit.setText("Méliuz")
    tab.percent_edit.setText("3,5")

    tab.add_button.click()

    [command] = mediator.sent_of(AddCashbackRule)
    assert (command.source, command.provider, command.kind) == ("Kabum", "Méliuz", "portal")
    assert str(command.percent) == "3.5"
    assert tab.status_label.text() == "Regra adicionada (versão 1)."


def test_an_invalid_cashback_form_sends_nothing(shown: Any) -> None:
    mediator = sources_mediator()
    widget = sources_widget(mediator)
    shown(widget)
    widget.cashback_tab.provider_edit.setText("Méliuz")
    widget.cashback_tab.percent_edit.setText("500")

    widget.cashback_tab.add_button.click()

    assert not mediator.sent_of(AddCashbackRule)
    assert not widget.cashback_tab.error_label.isHidden()


def test_desligar_and_ligar_send_the_switch_for_the_selected_provider(shown: Any) -> None:
    mediator = sources_mediator()
    mediator.reply(ListCashbackRules, (a_rule(),))
    mediator.reply(SetCashbackEnabled, CashbackSwitched("Méliuz", False, True))
    widget = sources_widget(mediator)
    shown(widget)
    tab = widget.cashback_tab
    tab.table.selectRow(0)

    tab.off_button.click()
    tab.on_button.click()

    assert mediator.sent_of(SetCashbackEnabled) == [
        SetCashbackEnabled("Méliuz", False),
        SetCashbackEnabled("Méliuz", True),
    ]


def test_the_switch_with_nothing_selected_sends_nothing(shown: Any) -> None:
    mediator = sources_mediator()
    widget = sources_widget(mediator)
    shown(widget)

    widget.cashback_tab.off_button.click()

    assert not mediator.sent_of(SetCashbackEnabled)
