from cava.core.alerts.application.commands.report_plan_state import ReportPlanState
from cava.core.purchasing.application.ports.purchase_list_alerts import PurchaseListReport
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok


class AlertingPurchaseListAlerts:
    """Reports a marked list to the Alerts context; it takes the mediator so it can be built before the handlers."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def report(self, report: PurchaseListReport) -> None:
        match self._mediator.send(
            ReportPlanState(
                shopping_list_id=report.shopping_list_id,
                shopping_list_name=report.shopping_list_name,
                version=report.version,
                deadline_met=report.deadline_met,
                is_complete=report.is_complete,
                event=report.event,
            )
        ):
            case Ok():
                return
            case Err(error):
                raise RuntimeError(f"cannot report the plan state: {error}")
