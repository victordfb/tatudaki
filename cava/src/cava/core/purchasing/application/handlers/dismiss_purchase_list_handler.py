from cava.core.purchasing.application.commands.dismiss_purchase_list import (
    AlreadyDismissed,
    DismissPurchaseList,
    DismissPurchaseListError,
    PurchaseListDismissed,
    PurchaseListNotFound,
)
from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest
from cava.core.purchasing.application.ports.purchase_list_repository import PurchaseListRepository
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class DismissPurchaseListHandler:
    def __init__(self, purchase_lists: PurchaseListRepository, clock: Clock) -> None:
        self._purchase_lists = purchase_lists
        self._clock = clock

    def handle(self, request: DismissPurchaseList) -> Result[PurchaseListDismissed, DismissPurchaseListError]:
        reason = request.reason.strip()
        if not reason:
            return Err(InvalidPurchaseRequest("say why the list is dismissed"))
        if not request.dismissed_by.strip():
            return Err(InvalidPurchaseRequest("say who dismissed the list"))
        purchase_list = self._purchase_lists.get(request.shopping_list_id)
        if purchase_list is None:
            return Err(PurchaseListNotFound(request.shopping_list_id))
        if purchase_list.is_dismissed:
            return Err(AlreadyDismissed(request.shopping_list_id))
        dismissed = purchase_list.dismiss(reason, request.dismissed_by, self._clock.now())
        self._purchase_lists.save(dismissed)
        assert dismissed.dismissed_at is not None
        assert dismissed.dismissed_by is not None
        return Ok(
            PurchaseListDismissed(request.shopping_list_id, reason, dismissed.dismissed_by, dismissed.dismissed_at)
        )
