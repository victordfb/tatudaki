from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from cava.core.shared_kernel.clock import in_business_time_zone
from cava.core.shared_kernel.money import Money


class ReferenceKind(StrEnum):
    FIRST_PLAN = "first_plan"
    ALERTED = "alerted"


@dataclass(frozen=True, slots=True)
class ListReference:
    """The total a saved list has to beat: the last total that alerted, else its oldest complete plan's."""

    shopping_list_id: UUID
    total: Money
    kind: ReferenceKind
    set_at: datetime
    source_plan_id: UUID

    def __post_init__(self) -> None:
        object.__setattr__(self, "set_at", in_business_time_zone(self.set_at))
