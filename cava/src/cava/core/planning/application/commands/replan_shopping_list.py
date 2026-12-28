from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cava.core.planning.application.commands.create_buy_plan import MissingShippingFees, PlanningFailed
from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives and Money only, never planning-domain types.


@dataclass(frozen=True, slots=True)
class ShoppingListReplanned:
    buy_plan_id: UUID
    shopping_list_id: UUID
    pay_now: Money
    cashback: Money
    real_total: Money
    deadline_met: bool | None
    is_complete: bool
    proven_optimal: bool
    new_version: bool = True  # False: a list still to buy kept its Current plan, and the ids and totals are its own
    version: int = 1  # of the plan above (BR-BP-30)
    reasons: tuple[str, ...] = ()  # why it is a new version, when it is one (BR-BP-31)


@dataclass(frozen=True, slots=True)
class UnknownShoppingList:
    shopping_list_id: UUID

    @property
    def message(self) -> str:
        return f"unknown shopping list: {self.shopping_list_id}"


@dataclass(frozen=True, slots=True)
class ShoppingListNotReplannable:
    """A list bought in part is not re-planned as a whole (use `ReplanRemaining`), and a dismissed one never is."""

    shopping_list_id: UUID
    reason: Literal["frozen", "dismissed"]

    @property
    def message(self) -> str:
        return f"shopping list {self.shopping_list_id} is {self.reason} and is not planned again as a whole"


type ReplanShoppingListError = UnknownShoppingList | ShoppingListNotReplannable | MissingShippingFees | PlanningFailed


@dataclass(frozen=True, slots=True)
class ReplanShoppingList(Command[ShoppingListReplanned, ReplanShoppingListError]):
    """A new plan for a saved list with the data collected now; the list itself never changes."""

    shopping_list_id: UUID
