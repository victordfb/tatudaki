from dataclasses import dataclass
from datetime import date
from uuid import UUID

from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest
from cava.core.shared_kernel.messaging import Command


@dataclass(frozen=True, slots=True)
class PurchaseNotFound:
    purchase_id: UUID

    @property
    def message(self) -> str:
        return f"purchase {self.purchase_id} does not exist"


@dataclass(frozen=True, slots=True)
class InvalidArrival:
    """Before the day it was placed, or after today."""

    reason: str

    @property
    def message(self) -> str:
        return self.reason


@dataclass(frozen=True, slots=True)
class ArrivalAlreadyRecorded:
    purchase_id: UUID

    @property
    def message(self) -> str:
        return f"the arrival of purchase {self.purchase_id} was already recorded"


type RecordArrivalError = PurchaseNotFound | InvalidArrival | ArrivalAlreadyRecorded | InvalidPurchaseRequest


@dataclass(frozen=True, slots=True)
class ArrivalRecorded:
    purchase_id: UUID
    arrived_on: date
    arrival_business_days: int  # from the day it was placed to the day it arrived


@dataclass(frozen=True, slots=True)
class RecordArrival(Command[ArrivalRecorded, RecordArrivalError]):
    """The day a recorded order reached the workshop; the business days it took correct the shipping estimate."""

    purchase_id: UUID
    arrived_on: date
    recorded_by: str
