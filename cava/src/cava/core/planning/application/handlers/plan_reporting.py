import logging
from typing import Literal

from cava.core.planning.application.ports.plan_alerts import PlanAlerts, PlanReport
from cava.core.planning.domain.buy_plan import BuyPlan
from cava.core.planning.domain.shopping_list import ShoppingList

_logger = logging.getLogger(__name__)


def report_current_plan(
    alerts: PlanAlerts | None,
    shopping_list: ShoppingList,
    current: BuyPlan,
    version: int,
    event: Literal["new_version", "checked"],
    *,
    previous: BuyPlan | None = None,
    previous_version: int | None = None,
    reasons: tuple[str, ...] = (),
) -> None:
    """Tells the alerts about the Current plan; an alert that fails never fails the plan (BR-MON-13)."""
    if alerts is None:
        return
    try:
        alerts.report(
            PlanReport(
                shopping_list_id=shopping_list.shopping_list_id.value,
                shopping_list_name=shopping_list.name,
                version=version,
                deadline_met=current.deadline_met,
                is_complete=current.is_complete,
                event=event,
                previous_version=previous_version,
                previous_real_total=None if previous is None else previous.real_total,
                real_total=current.real_total,
                reasons=reasons,
            )
        )
    except Exception:
        _logger.exception("Reporting the plan of list %s to the alerts failed", shopping_list.shopping_list_id.value)
