from dataclasses import dataclass
from uuid import UUID

from cava.core.planning.application.commands.create_buy_plan import MissingShippingFees, PlanningFailed
from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives and Money only, never planning-domain types.


@dataclass(frozen=True, slots=True)
class RemainingReplanned:
    buy_plan_id: UUID
    shopping_list_id: UUID
    fixed_orders: int  # the recorded orders, kept exactly as they were planned
    new_orders: int
    pay_now: Money
    cashback: Money
    real_total: Money
    deadline_met: bool | None
    is_complete: bool
    proven_optimal: bool


@dataclass(frozen=True, slots=True)
class ReplanListNotFound:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"unknown shopping list: {self.shopping_list_id}"


@dataclass(frozen=True, slots=True)
class NotToBuy:
    """The list is not marked "para comprar", or it was dismissed."""

    shopping_list_id: UUID
    dismissed: bool

    @property
    def message(self) -> str:
        if self.dismissed:
            return f"shopping list {self.shopping_list_id} was dismissed"
        return f"shopping list {self.shopping_list_id} is not marked to buy"


@dataclass(frozen=True, slots=True)
class NothingRecorded:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"nothing was recorded for shopping list {self.shopping_list_id}; plan it again instead"


@dataclass(frozen=True, slots=True)
class NothingRemaining:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"every line of shopping list {self.shopping_list_id} was recorded as bought"


type ReplanRemainingError = (
    ReplanListNotFound | NotToBuy | NothingRecorded | NothingRemaining | MissingShippingFees | PlanningFailed
)


@dataclass(frozen=True, slots=True)
class ReplanRemaining(Command[RemainingReplanned, ReplanRemainingError]):
    """A new plan for what is still to buy: the recorded orders stay exactly as they are, and the rest is planned with
    the data collected now (BR-BP-33). The list and its purchases never change."""

    shopping_list_id: UUID
    include_stale: bool = False
