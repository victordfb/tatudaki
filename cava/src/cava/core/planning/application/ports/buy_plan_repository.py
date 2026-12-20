from typing import Protocol

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId


class BuyPlanRepository(Protocol):
    def add(self, buy_plan: BuyPlan) -> None: ...

    def get(self, buy_plan_id: BuyPlanId) -> BuyPlan | None: ...

    def list_all(self) -> tuple[BuyPlan, ...]:
        """Newest first: created_at descending, then id descending."""
        ...
