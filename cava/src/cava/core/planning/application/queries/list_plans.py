from dataclasses import dataclass
from datetime import datetime
from typing import Never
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


@dataclass(frozen=True, slots=True)
class ListPlans(Query[tuple[BuyPlanSummary, ...], Never]):
    pass
