from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest
from cava.core.purchasing.application.commands.record_arrival import (
    ArrivalAlreadyRecorded,
    ArrivalRecorded,
    InvalidArrival,
    PurchaseNotFound,
    RecordArrival,
    RecordArrivalError,
)
from cava.core.purchasing.application.ports.purchase_repository import PurchaseRepository
from cava.core.purchasing.domain.purchase import PurchaseId
from cava.core.shared_kernel.business_calendar import BusinessCalendar
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class RecordArrivalHandler:
    def __init__(self, purchases: PurchaseRepository, calendar: BusinessCalendar, clock: Clock) -> None:
        self._purchases = purchases
        self._calendar = calendar
        self._clock = clock

    def handle(self, request: RecordArrival) -> Result[ArrivalRecorded, RecordArrivalError]:
        if not request.recorded_by.strip():
            return Err(InvalidPurchaseRequest("say who recorded the arrival"))
        purchase = self._purchases.get(PurchaseId(request.purchase_id))
        if purchase is None:
            return Err(PurchaseNotFound(request.purchase_id))
        if purchase.is_arrived:
            return Err(ArrivalAlreadyRecorded(request.purchase_id))
        placed_on = purchase.placed_at.astimezone(BUSINESS_TIME_ZONE).date()
        if request.arrived_on < placed_on:
            return Err(InvalidArrival(f"it cannot arrive on {request.arrived_on}, before it was placed on {placed_on}"))
        now = self._clock.now()
        if request.arrived_on > now.date():
            return Err(InvalidArrival(f"it cannot arrive on {request.arrived_on}, after today"))
        business_days = self._calendar.business_days_between(placed_on, request.arrived_on)
        self._purchases.set_arrival(purchase.purchase_id, request.arrived_on, business_days, request.recorded_by, now)
        return Ok(ArrivalRecorded(request.purchase_id, request.arrived_on, business_days))
