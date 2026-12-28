from typing import Protocol

from cava.core.planning.domain.buy_plan import BuyPlan, BuyPlanId
from cava.core.planning.domain.shopping_list import ShoppingListId


class BuyPlanRepository(Protocol):
    def add(self, buy_plan: BuyPlan) -> None: ...

    def get(self, buy_plan_id: BuyPlanId) -> BuyPlan | None: ...

    def list_all(self) -> tuple[BuyPlan, ...]:
        """Newest first: created_at descending, then id descending."""
        ...

    def list_for(self, shopping_list_id: ShoppingListId) -> tuple[BuyPlan, ...]:
        """The plans of one shopping list, oldest first: created_at ascending, then id ascending."""
        ...
