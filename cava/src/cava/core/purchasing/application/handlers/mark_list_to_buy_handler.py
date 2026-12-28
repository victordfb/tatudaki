import logging

from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed, ListNotFound
from cava.core.purchasing.application.commands.mark_list_to_buy import (
    ListHasNoPlan,
    ListMarkedToBuy,
    MarkListToBuy,
    MarkListToBuyError,
    QuoteListCannotBeBought,
)
from cava.core.purchasing.application.ports.planned_plans import PlannedPlan, PlannedPlans
from cava.core.purchasing.application.ports.purchase_list_alerts import PurchaseListAlerts, PurchaseListReport
from cava.core.purchasing.application.ports.purchase_list_repository import PurchaseListRepository
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result

_logger = logging.getLogger(__name__)


class MarkListToBuyHandler:
    def __init__(
        self,
        purchase_lists: PurchaseListRepository,
        planned_plans: PlannedPlans,
        clock: Clock,
        purchase_list_alerts: PurchaseListAlerts | None = None,
    ) -> None:
        self._purchase_lists = purchase_lists
        self._planned_plans = planned_plans
        self._clock = clock
        self._purchase_list_alerts = purchase_list_alerts

    def handle(self, request: MarkListToBuy) -> Result[ListMarkedToBuy, MarkListToBuyError]:
        if not request.marked_by.strip():
            return Err(InvalidPurchaseRequest("say who marked the list"))
        info = self._planned_plans.list_info(request.shopping_list_id)
        if info is None:
            return Err(ListNotFound(request.shopping_list_id))
        existing = self._purchase_lists.get(request.shopping_list_id)
        if existing is not None and existing.is_dismissed:
            return Err(ListDismissed(request.shopping_list_id))
        if info.mode != "purchase":
            return Err(QuoteListCannotBeBought(request.shopping_list_id))
        plans = self._planned_plans.plans_of(request.shopping_list_id)
        if not plans:
            return Err(ListHasNoPlan(request.shopping_list_id))
        latest = plans[-1]
        purchase_list = existing
        if purchase_list is None:
            purchase_list = PurchaseList.mark(request.shopping_list_id, request.marked_by, self._clock.now())
            self._purchase_lists.add(purchase_list)
            self._report_ready(info.name, latest)
        return Ok(
            ListMarkedToBuy(
                request.shopping_list_id,
                latest.plan_id,
                latest.version,
                purchase_list.marked_at,
                purchase_list.marked_by,
                purchase_list.is_frozen,
                purchase_list.origin.value,
            )
        )

    def _report_ready(self, list_name: str, latest: PlannedPlan) -> None:
        """A list marked for the first time is news; an alert that fails never fails the mark (BR-MON-13)."""
        if self._purchase_list_alerts is None:
            return
        try:
            self._purchase_list_alerts.report(
                PurchaseListReport(
                    latest.shopping_list_id, list_name, latest.version, latest.deadline_met, latest.is_complete
                )
            )
        except Exception:
            _logger.exception("Reporting the list %s marked to buy to the alerts failed", latest.shopping_list_id)
