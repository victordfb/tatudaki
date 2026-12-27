from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives and Money only, never planning-domain types.

SOLVER_TIME_LIMIT = timedelta(seconds=5)


@dataclass(frozen=True, slots=True)
class ShoppingListLine:
    label: str
    quantity: int
    accepted_products: tuple[str, ...]
    used_allowed: bool = False
    refs: tuple[str, ...] = ()
    extra_units_cap: int = 1


@dataclass(frozen=True, slots=True)
class UsefulExtraItem:
    """An optional item, bought (one new unit at most) only when it lowers the real total."""

    label: str
    accepted_products: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BuyPlanCreated:
    buy_plan_id: UUID
    shopping_list_id: UUID
    pay_now: Money
    cashback: Money
    real_total: Money
    deadline_met: bool | None  # None: the list has no deadline


@dataclass(frozen=True, slots=True)
class InvalidShoppingList:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "invalid shopping list: " + "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class NoOffersForLines:
    line_labels: tuple[str, ...]
    stale_only_labels: tuple[str, ...] = ()  # the lines above that include_stale would give offers to
    undated_only_labels: tuple[str, ...] = ()  # the lines above that offers without an arrival date would serve

    @property
    def message(self) -> str:
        message = "no offers for: " + ", ".join(self.line_labels)
        if self.stale_only_labels:
            message += f" (only stale offers for: {', '.join(self.stale_only_labels)})"
        if self.undated_only_labels:
            message += f" (only offers without an arrival date for: {', '.join(self.undated_only_labels)})"
        return message


@dataclass(frozen=True, slots=True)
class MissingShippingFees:
    order_groups: tuple[str, ...]  # display names

    @property
    def message(self) -> str:
        return "no shipping fee for: " + ", ".join(self.order_groups)


@dataclass(frozen=True, slots=True)
class DemandCannotBeMet:
    @property
    def message(self) -> str:
        return "the offers cannot cover every line (stock or per-customer limits)"


@dataclass(frozen=True, slots=True)
class PlanningFailed:
    reason: str

    @property
    def message(self) -> str:
        return f"planning failed: {self.reason}"


type CreateBuyPlanError = (
    InvalidShoppingList | NoOffersForLines | MissingShippingFees | DemandCannotBeMet | PlanningFailed
)


@dataclass(frozen=True, slots=True)
class CreateBuyPlan(Command[BuyPlanCreated, CreateBuyPlanError]):
    list_name: str
    lines: tuple[ShoppingListLine, ...]
    mode: Literal["purchase", "quote"] = "purchase"
    useful_extras: tuple[UsefulExtraItem, ...] = ()
    include_stale: bool = False  # only a person sets it, for this request; monitoring and Kafka requests must not
    deadline: date | None = None  # the last day the parts may reach the workshop; None: whenever
