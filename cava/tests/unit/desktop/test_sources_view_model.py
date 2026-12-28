import pytest

from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.collection.application.commands.collect_offers import CollectOffers, InvalidCollectionRequest
from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.identification.application.commands.identify_product import IdentifyProduct, UnknownListings
from cava.core.monitoring.application.queries.list_monitoring_runs import ListMonitoringRuns
from cava.core.monitoring.application.queries.list_search_texts import ListSearchTexts
from cava.core.shared_kernel.result import Err
from cava.desktop.browser_launcher import BrowserOpenFailed
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import UNEXPECTED_ERROR
from cava.desktop.sources_view_model import SourcesViewModel
from tests.desktop_review_world import (
    FakeLauncher,
    ManualDispatcher,
    a_blocked_source,
    a_monitoring_run,
    a_source,
    a_source_run,
    collected,
)
from tests.desktop_world import FakeMediator, Recorder

TEXTS = ("ryzen 7 7800x3d", "ssd 1tb")
ML = "mercado-livre"
HEALTHY_ML = a_source(ML, "Mercado Livre", "healthy", results=42)


def scripted(*health: object, outcome: object = None) -> FakeMediator:
    mediator = FakeMediator()
    mediator.reply(ListSourcesHealth, *health)
    mediator.reply(ListMonitoringRuns, ())
    mediator.reply(ListSearchTexts, TEXTS)
    mediator.reply(CollectOffers, collected(a_source_run(ML)) if outcome is None else outcome)
    mediator.reply(IdentifyProduct, object())
    mediator.reply(ReconcileConnectorAlerts, object())
    return mediator


def loaded(mediator: FakeMediator, launcher: FakeLauncher | None = None) -> SourcesViewModel:
    view_model = SourcesViewModel(mediator, ImmediateDispatcher(), launcher)
    view_model.refresh()
    mediator.sent.clear()
    return view_model


def test_nothing_is_sent_at_construction() -> None:
    mediator = scripted(())
    SourcesViewModel(mediator, ImmediateDispatcher())

    assert mediator.sent == []


def test_refresh_reads_the_health_of_every_source() -> None:
    mediator = scripted((a_source("kabum", "Kabum"), a_blocked_source()))
    view_model = SourcesViewModel(mediator, ImmediateDispatcher())

    view_model.refresh()

    assert mediator.sent == [ListSourcesHealth()]
    assert [row.name for row in view_model.rows] == ["Kabum", "Mercado Livre"]
    assert view_model.state == "ready"
    assert view_model.message is None


def test_a_failed_refresh_shows_a_pt_br_message_and_keeps_the_rows() -> None:
    mediator = scripted((a_source(),))
    view_model = loaded(mediator)
    mediator.reply(ListSourcesHealth, RuntimeError("boom"))

    view_model.refresh()

    assert view_model.state == "error"
    assert view_model.message == UNEXPECTED_ERROR
    assert len(view_model.rows) == 1


def test_a_refresh_that_arrives_after_a_newer_one_is_dropped() -> None:
    dispatcher = ManualDispatcher()
    mediator = scripted((a_source("a", "Nova"),), (a_source("b", "Velha"),))
    view_model = SourcesViewModel(mediator, dispatcher)

    view_model.refresh()
    view_model.refresh()
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert [row.name for row in view_model.rows] == ["Nova"]


def test_run_now_sends_the_requests_in_order() -> None:
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert mediator.sent == [
        ListMonitoringRuns(limit=1),
        ListSearchTexts(),
        CollectOffers(searches=TEXTS, sources=(ML,)),
        IdentifyProduct(),
        ReconcileConnectorAlerts(),
        ListSourcesHealth(),
    ]


def test_a_cleared_source_shows_healthy_and_the_number_of_prices() -> None:
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.rows[0].health_text == "Saudável"
    assert view_model.row_message(ML) == "Concluída: 42 preços lidos. Saudável"
    assert view_model.busy_source is None


def test_a_source_still_blocked_after_the_run_says_to_ask_for_a_human_check_again() -> None:
    blocked_run = collected(a_source_run(ML, "failed", 0, 0, "human_check", "blocked"))
    mediator = scripted((a_blocked_source(),), (a_blocked_source(),), outcome=blocked_run)
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "Bloqueado: peça verificação humana de novo"


def test_a_source_that_becomes_blocked_now_does_not_say_again() -> None:
    blocked_run = collected(a_source_run(ML, "failed", 0, 0, "human_check", "blocked"))
    mediator = scripted((HEALTHY_ML,), (a_blocked_source(),), outcome=blocked_run)
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "Bloqueado: peça verificação humana"


def test_a_failed_run_names_the_kind_in_pt_br() -> None:
    failed_run = collected(a_source_run(ML, "failed", 0, 1, "timeout", "failing"))
    mediator = scripted((HEALTHY_ML,), (a_source(ML, "Mercado Livre", "failing", "run_failed"),), outcome=failed_run)
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "Falhou: o site demorou demais"


def test_a_run_that_read_nothing_says_there_was_nothing_to_read() -> None:
    nothing = collected(a_source_run(ML, "completed", 0, 0, None, None))
    mediator = scripted((a_source(ML, "Mercado Livre", None),), (a_source(ML, "Mercado Livre", None),), outcome=nothing)
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "Nada a ler: nenhum produto monitorado e nenhum anúncio aberto."
    assert view_model.rows[0].health_text == "Ainda não lida"


def test_the_collection_of_the_other_sources_in_the_result_is_ignored() -> None:
    result = collected(a_source_run("kabum", snapshots=1), a_source_run(ML, snapshots=7))
    mediator = scripted((HEALTHY_ML,), (HEALTHY_ML,), outcome=result)
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "Concluída: 7 preços lidos. Saudável"


def test_a_result_without_the_source_says_it_did_not_answer() -> None:
    mediator = scripted((HEALTHY_ML,), (HEALTHY_ML,), outcome=collected())
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "A fonte não respondeu à leitura."


def test_a_failed_identification_is_noted_but_does_not_hide_the_collection() -> None:
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    mediator.reply(IdentifyProduct, Err(UnknownListings(())))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == (
        "Concluída: 42 preços lidos. Saudável — a identificação falhou; veja o registro"
    )
    assert ReconcileConnectorAlerts() in mediator.sent
    assert view_model.rows[0].health_text == "Saudável"


def test_an_exception_in_the_identification_is_logged_and_noted() -> None:
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    mediator.reply(IdentifyProduct, RuntimeError("boom"))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert "a identificação falhou" in (view_model.row_message(ML) or "")
    assert ReconcileConnectorAlerts() in mediator.sent


def test_a_failed_reconcile_does_not_stop_the_run() -> None:
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    mediator.reply(ReconcileConnectorAlerts, RuntimeError("boom"))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "Concluída: 42 preços lidos. Saudável"
    assert mediator.sent[-1] == ListSourcesHealth()


def test_a_failed_health_read_after_the_run_keeps_the_rows_and_uses_the_outcome() -> None:
    mediator = scripted((a_blocked_source(),))
    mediator.reply(ListSourcesHealth, (a_blocked_source(),), RuntimeError("boom"))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "Concluída: 42 preços lidos. Saudável"
    assert view_model.rows[0].health_text == "Bloqueado"


def test_an_invalid_collection_request_shows_the_translation_and_skips_the_rest() -> None:
    mediator = scripted((a_blocked_source(),))
    mediator.reply(CollectOffers, Err(InvalidCollectionRequest(("unknown source",))))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == "O pedido de leitura não é válido."
    assert IdentifyProduct() not in mediator.sent
    assert ReconcileConnectorAlerts() not in mediator.sent
    assert view_model.busy_source is None


def test_an_unexpected_exception_while_collecting_shows_the_unexpected_message_and_clears_busy() -> None:
    mediator = scripted((a_blocked_source(),))
    mediator.reply(CollectOffers, RuntimeError("boom"))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == UNEXPECTED_ERROR
    assert view_model.busy_source is None
    assert IdentifyProduct() not in mediator.sent
    assert ReconcileConnectorAlerts() not in mediator.sent


def test_a_failure_to_read_the_search_texts_stops_the_run() -> None:
    mediator = scripted((a_blocked_source(),))
    mediator.reply(ListSearchTexts, RuntimeError("boom"))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == UNEXPECTED_ERROR
    assert not mediator.sent_of(CollectOffers)


def test_a_running_monitoring_run_refuses_the_collection() -> None:
    mediator = scripted((a_blocked_source(),))
    mediator.reply(ListMonitoringRuns, (a_monitoring_run("running"),))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert view_model.row_message(ML) == ("Há uma rodada de monitoramento em andamento; tente de novo quando terminar.")
    assert not mediator.sent_of(CollectOffers)
    assert mediator.sent == [ListMonitoringRuns(limit=1)]
    assert view_model.busy_source is None


def test_a_finished_latest_monitoring_run_does_not_refuse() -> None:
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    mediator.reply(ListMonitoringRuns, (a_monitoring_run("completed"),))
    view_model = loaded(mediator)

    view_model.run_now(ML)

    assert mediator.sent_of(CollectOffers)


def test_an_open_browser_refuses_the_run_and_sends_nothing() -> None:
    mediator = scripted((a_blocked_source(),))
    view_model = loaded(mediator, FakeLauncher(open_now=True))

    view_model.run_now(ML)

    assert mediator.sent == []
    assert view_model.row_message(ML) == "Feche o navegador desta fonte antes de executar."
    assert view_model.busy_source is None


def test_while_a_run_is_going_the_source_is_busy_and_a_second_run_is_ignored() -> None:
    dispatcher = ManualDispatcher()
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    view_model = SourcesViewModel(mediator, dispatcher)
    view_model.refresh()
    dispatcher.finish_all()
    mediator.sent.clear()

    view_model.run_now(ML)
    view_model.run_now(ML)
    view_model.run_now("kabum")

    assert view_model.busy_source == ML
    assert view_model.row_message(ML) == "Executando..."
    assert view_model.can_run(ML) is False
    assert view_model.can_run("kabum") is False
    assert len(dispatcher.pending) == 1
    dispatcher.finish_all()
    assert len(mediator.sent_of(CollectOffers)) == 1
    assert view_model.busy_source is None
    assert view_model.can_run(ML) is True


def test_the_busy_source_cannot_open_its_browser() -> None:
    dispatcher = ManualDispatcher()
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    launcher = FakeLauncher()
    view_model = SourcesViewModel(mediator, dispatcher, launcher)

    view_model.run_now(ML)

    assert view_model.can_open(ML) is False
    assert view_model.can_open("kabum") is True


def test_listeners_hear_the_start_and_the_end_of_a_run() -> None:
    mediator = scripted((a_blocked_source(),), (HEALTHY_ML,))
    view_model = loaded(mediator)
    recorder = Recorder()
    view_model.add_listener(recorder)

    view_model.run_now(ML)

    assert len(recorder.calls) == 2


def test_open_browser_calls_the_launcher_once_and_says_what_to_do() -> None:
    mediator = scripted((a_blocked_source(),))
    launcher = FakeLauncher()
    view_model = loaded(mediator, launcher)

    view_model.open_browser(ML)

    assert launcher.opened == [ML]
    assert view_model.row_message(ML) == (
        "Navegador aberto no perfil de Mercado Livre. "
        "Resolva a verificação, feche o navegador e clique em Executar agora."
    )
    assert mediator.sent == []


def test_a_launcher_failure_shows_the_pt_br_message_and_changes_nothing_else() -> None:
    mediator = scripted((a_blocked_source(),))
    launcher = FakeLauncher(Err(BrowserOpenFailed("the Playwright Chromium was not found")))
    view_model = loaded(mediator, launcher)

    view_model.open_browser(ML)

    message = view_model.row_message(ML) or ""
    assert message.startswith("Não foi possível abrir o navegador")
    assert "Chromium was not found" not in message
    assert view_model.rows[0].health_text == "Bloqueado"
    assert view_model.busy_source is None


def test_a_launcher_that_raises_shows_the_unexpected_message() -> None:
    class Raising(FakeLauncher):
        def open(self, source_id: str):  # type: ignore[no-untyped-def]
            raise RuntimeError("boom")

    view_model = loaded(scripted((a_blocked_source(),)), Raising())

    view_model.open_browser(ML)

    assert view_model.row_message(ML) == UNEXPECTED_ERROR


def test_without_a_launcher_the_browser_cannot_be_opened() -> None:
    view_model = loaded(scripted((a_blocked_source(),)))

    assert view_model.can_open_browser is False
    assert view_model.can_open(ML) is False
    view_model.open_browser(ML)
    assert view_model.row_message(ML) == "Não há como abrir o navegador neste computador."


def test_with_a_launcher_the_browser_can_be_opened() -> None:
    view_model = loaded(scripted((a_blocked_source(),)), FakeLauncher())

    assert view_model.can_open_browser is True
    assert view_model.can_open(ML) is True


@pytest.mark.parametrize("source", [ML, "kabum"])
def test_an_unknown_row_name_falls_back_to_the_source_id_when_opening(source: str) -> None:
    launcher = FakeLauncher()
    view_model = SourcesViewModel(scripted(()), ImmediateDispatcher(), launcher)

    view_model.open_browser(source)

    assert source in (view_model.row_message(source) or "")
