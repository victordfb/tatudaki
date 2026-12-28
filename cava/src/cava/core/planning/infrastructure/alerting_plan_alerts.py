from cava.core.alerts.application.commands.report_plan_state import ReportPlanState
from cava.core.planning.application.ports.plan_alerts import PlanReport
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok


class AlertingPlanAlerts:
    """Reports a plan to the Alerts context; it takes the mediator so it can be built before the alert handlers."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def report(self, report: PlanReport) -> None:
        match self._mediator.send(
            ReportPlanState(
                shopping_list_id=report.shopping_list_id,
                shopping_list_name=report.shopping_list_name,
                version=report.version,
                deadline_met=report.deadline_met,
                is_complete=report.is_complete,
                event=report.event,
                previous_version=report.previous_version,
                previous_real_total=None
                if report.previous_real_total is None
                else str(report.previous_real_total.amount),
                real_total=None if report.real_total is None else str(report.real_total.amount),
                reasons=report.reasons,
            )
        ):
            case Ok():
                return
            case Err(error):
                raise RuntimeError(f"cannot report the plan state: {error}")
