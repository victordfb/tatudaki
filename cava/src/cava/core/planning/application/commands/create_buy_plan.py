from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from cava.core.shared_kernel.messaging import Command
from cava.core.shared_kernel.money import Money

# Entry modules may import this module, so it carries primitives and Money only, never planning-domain types.

SOLVER_TIME_LIMIT = timedelta(seconds=5)


@dataclass(frozen=True, slots=True)
class ItemIdentifiers:
    """One item as a person or another system names it. Codes that cannot be used are ignored and reported."""

    ean: str | None = None
    mpn: str | None = None
    brand: str | None = None
    model: str | None = None


@dataclass(frozen=True, slots=True)
class ShoppingListLine:
    """Says what it accepts either by Cava product id or by identifiers, never both."""

    label: str
    quantity: int
    accepted_products: tuple[str, ...] = ()
    used_allowed: bool = False
    refs: tuple[str, ...] = ()
    extra_units_cap: int = 1
    accepted_items: tuple[ItemIdentifiers, ...] = ()  # the main item first, then its alternatives


@dataclass(frozen=True, slots=True)
class UsefulExtraItem:
    """An optional item, bought (one new unit at most) only when it lowers the real total."""

    label: str
    accepted_products: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class LineResolution:
    """What the identifiers of a line turned out to be; feedback for the request, not saved."""

    line_number: int
    accepted_products: tuple[str, ...]  # none when the line is rejected
    created_products: tuple[str, ...]  # those that Cava did not know before
    rejection: Literal["identifier_conflict", "no_usable_identifier", "ambiguous_model"] | None
    rejection_detail: str | None
    ignored_codes: tuple[str, ...]  # an EAN that is not valid, or an MPN without a brand


@dataclass(frozen=True, slots=True)
class BuyPlanCreated:
    buy_plan_id: UUID
    shopping_list_id: UUID
    pay_now: Money
    cashback: Money
    real_total: Money
    deadline_met: bool | None  # None: the list has no deadline, or nothing is bought
    is_complete: bool  # False: some lines cannot be bought, maybe all; GetPlan says which and why
    proven_optimal: bool  # False: the time limit came first, and a cheaper plan may exist
    line_resolutions: tuple[LineResolution, ...] = ()  # one per line given by identifiers


@dataclass(frozen=True, slots=True)
class InvalidShoppingList:
    problems: tuple[str, ...]

    @property
    def message(self) -> str:
        return "invalid shopping list: " + "; ".join(self.problems)


@dataclass(frozen=True, slots=True)
class MissingShippingFees:
    order_groups: tuple[str, ...]  # display names

    @property
    def message(self) -> str:
        return "no shipping fee for: " + ", ".join(self.order_groups)


@dataclass(frozen=True, slots=True)
class PlanningFailed:
    reason: str

    @property
    def message(self) -> str:
        return f"planning failed: {self.reason}"


type CreateBuyPlanError = InvalidShoppingList | MissingShippingFees | PlanningFailed


@dataclass(frozen=True, slots=True)
class CreateBuyPlan(Command[BuyPlanCreated, CreateBuyPlanError]):
    list_name: str
    lines: tuple[ShoppingListLine, ...]
    mode: Literal["purchase", "quote"] = "purchase"
    useful_extras: tuple[UsefulExtraItem, ...] = ()
    include_stale: bool = False  # only a person sets it, for this request; monitoring and Kafka requests must not
    deadline: date | None = None  # the last day the parts may reach the workshop; None: whenever
