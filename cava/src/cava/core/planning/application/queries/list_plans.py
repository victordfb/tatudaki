from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal, Never
from uuid import UUID

from cava.core.shared_kernel.messaging import Query
from cava.core.shared_kernel.money import Money


@dataclass(frozen=True, slots=True)
class BuyPlanSummary:
    buy_plan_id: UUID
    shopping_list_id: UUID
    shopping_list_name: str
    created_at: datetime  # aware, America/Sao_Paulo
    source_order_count: int
    pay_now: Money
    cashback: Money
    real_total: Money
    data_as_of: datetime | None  # oldest price the plan buys at; None: nothing bought, or not recorded
    uses_stale_data: bool
    deadline: date | None
    deadline_met: bool | None  # None: the plan has no deadline, or buys nothing
    is_complete: bool  # False: some lines are unfulfillable
    proven_optimal: bool | None  # False: a cheaper plan may exist; None: saved before it was recorded
    version: int = 1  # 1-based position among the list's plans
    status: Literal["current", "superseded"] = "current"  # only the latest plan of a list is current
    version_reasons: tuple[str, ...] = ()  # empty: not a kept re-plan version


@dataclass(frozen=True, slots=True)
class ListPlans(Query[tuple[BuyPlanSummary, ...], Never]):
    pass
