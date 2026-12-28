import logging
from dataclasses import dataclass, field, replace
from datetime import timedelta

import pytest

from cava.core.alerts.application.commands.report_plan_state import PlanStateReported, ReportPlanState
from cava.core.planning.application.ports.plan_alerts import PlanReport
from cava.core.planning.infrastructure.alerting_plan_alerts import AlertingPlanAlerts
from cava.core.purchasing.application.commands.mark_list_to_buy import ListHasNoPlan, MarkListToBuy
from cava.core.purchasing.application.handlers.mark_list_to_buy_handler import MarkListToBuyHandler
from cava.core.purchasing.application.ports.purchase_list_alerts import PurchaseListReport
from cava.core.purchasing.infrastructure.alerting_purchase_list_alerts import AlertingPurchaseListAlerts
from cava.core.purchasing.infrastructure.in_memory import InMemoryPlannedPlans
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, Tracking


@dataclass
class RecordingAlerts:
    reports: list[PurchaseListReport] = field(default_factory=list)
    failure: Exception | None = None

    def report(self, report: PurchaseListReport) -> None:
        self.reports.append(report)
        if self.failure is not None:
            raise self.failure


def a_marking(alerts: RecordingAlerts | None, **tracking_options: object) -> tuple[Tracking, MarkListToBuyHandler]:
    tracking = Tracking(**tracking_options)  # type: ignore[arg-type]
    handler = MarkListToBuyHandler(tracking.purchase_lists, tracking.planned_plans, tracking.clock, alerts)
    return tracking, handler


def test_the_first_mark_reports_ready_with_the_latest_plan_of_the_list() -> None:
    alerts = RecordingAlerts()
    tracking, handler = a_marking(alerts, name="Upgrade")

    assert isinstance(handler.handle(MarkListToBuy(tracking.list_id, "victor")), Ok)

    assert alerts.reports == [PurchaseListReport(tracking.list_id, "Upgrade", 2, None, True, "ready")]


def test_marking_again_reports_nothing() -> None:
    alerts = RecordingAlerts()
    tracking, handler = a_marking(alerts)
    handler.handle(MarkListToBuy(tracking.list_id, "victor"))
    tracking.clock.advance(timedelta(days=1))

    handler.handle(MarkListToBuy(tracking.list_id, "ana"))

    assert len(alerts.reports) == 1


def test_a_list_whose_latest_plan_is_late_or_incomplete_carries_both_conditions_in_the_report() -> None:
    alerts = RecordingAlerts()
    tracking, handler = a_marking(alerts)
    late = replace(tracking.v2, deadline_met=False, is_complete=False)
    planned_plans = InMemoryPlannedPlans((tracking.v1, late), (tracking.info,))
    handler = MarkListToBuyHandler(tracking.purchase_lists, planned_plans, tracking.clock, alerts)

    handler.handle(MarkListToBuy(tracking.list_id, "victor"))

    [report] = alerts.reports
    assert (report.deadline_met, report.is_complete, report.version) == (False, False, 2)


@pytest.mark.parametrize("request_options", [{"mode": "quote"}, {"versions": 0}])
def test_a_refused_mark_reports_nothing(request_options: dict[str, object]) -> None:
    alerts = RecordingAlerts()
    tracking, handler = a_marking(alerts, **request_options)

    result = handler.handle(MarkListToBuy(tracking.list_id, "victor"))

    assert isinstance(result, Err)
    assert alerts.reports == []
    assert tracking.purchase_lists.get(tracking.list_id) is None


def test_a_blank_marker_is_refused_without_a_report() -> None:
    alerts = RecordingAlerts()
    tracking, handler = a_marking(alerts)

    assert isinstance(handler.handle(MarkListToBuy(tracking.list_id, "  ")), Err)
    assert alerts.reports == []


def test_a_list_without_a_plan_is_refused_as_before() -> None:
    alerts = RecordingAlerts()
    tracking, handler = a_marking(alerts, versions=0)

    assert handler.handle(MarkListToBuy(tracking.list_id, "victor")) == Err(ListHasNoPlan(tracking.list_id))


def test_a_failing_alert_never_fails_the_mark_and_the_list_stays_marked(caplog: pytest.LogCaptureFixture) -> None:
    alerts = RecordingAlerts(failure=RuntimeError("channel down"))
    tracking, handler = a_marking(alerts)

    with caplog.at_level(logging.ERROR):
        result = handler.handle(MarkListToBuy(tracking.list_id, "victor"))

    assert isinstance(result, Ok)
    assert result.value.marked_at == NOW
    assert tracking.purchase_lists.get(tracking.list_id) is not None
    [record] = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert isinstance(record.exc_info, tuple)
    assert record.exc_info[0] is RuntimeError


def test_a_handler_without_alerts_still_marks() -> None:
    tracking, handler = a_marking(None)

    assert isinstance(handler.handle(MarkListToBuy(tracking.list_id, "victor")), Ok)


class RecordingMediator:
    def __init__(self, outcome: object | None = None) -> None:
        self.sent: list[object] = []
        self.outcome = outcome if outcome is not None else Ok(PlanStateReported((), ()))

    def send(self, request):
        self.sent.append(request)
        return self.outcome


def test_the_purchasing_adapter_sends_a_report_plan_state_command_with_primitives_only() -> None:
    mediator = RecordingMediator()
    tracking = Tracking()

    AlertingPurchaseListAlerts(mediator).report(PurchaseListReport(tracking.list_id, "Upgrade", 2, False, False))

    assert mediator.sent == [
        ReportPlanState(
            shopping_list_id=tracking.list_id,
            shopping_list_name="Upgrade",
            version=2,
            deadline_met=False,
            is_complete=False,
            event="ready",
        )
    ]


def test_the_purchasing_adapter_raises_when_the_mediator_answers_an_error() -> None:
    mediator = RecordingMediator(Err("no handler"))

    with pytest.raises(RuntimeError, match="cannot report the plan state"):
        AlertingPurchaseListAlerts(mediator).report(PurchaseListReport(Tracking().list_id, "Upgrade", 1, None, True))


def test_the_planning_adapter_turns_money_into_decimal_text_and_keeps_the_reasons() -> None:
    mediator = RecordingMediator()
    list_id = Tracking().list_id

    AlertingPlanAlerts(mediator).report(
        PlanReport(
            shopping_list_id=list_id,
            shopping_list_name="Upgrade",
            version=2,
            deadline_met=True,
            is_complete=True,
            event="new_version",
            previous_version=1,
            previous_real_total=Money.of("9800.00"),
            real_total=Money.of("9529.99"),
            reasons=("total_changed", "offer_invalidated"),
        )
    )

    assert mediator.sent == [
        ReportPlanState(
            shopping_list_id=list_id,
            shopping_list_name="Upgrade",
            version=2,
            deadline_met=True,
            is_complete=True,
            event="new_version",
            previous_version=1,
            previous_real_total="9800.00",
            real_total="9529.99",
            reasons=("total_changed", "offer_invalidated"),
        )
    ]


def test_the_planning_adapter_passes_missing_totals_as_none() -> None:
    mediator = RecordingMediator()

    AlertingPlanAlerts(mediator).report(PlanReport(Tracking().list_id, "Upgrade", 1, None, True, "checked"))

    [sent] = mediator.sent
    assert isinstance(sent, ReportPlanState)
    assert (sent.previous_real_total, sent.real_total, sent.previous_version, sent.reasons) == (None, None, None, ())


def test_the_planning_adapter_raises_when_the_mediator_answers_an_error() -> None:
    with pytest.raises(RuntimeError, match="cannot report the plan state"):
        AlertingPlanAlerts(RecordingMediator(Err("boom"))).report(
            PlanReport(Tracking().list_id, "Upgrade", 1, None, True, "checked")
        )
