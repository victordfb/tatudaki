from typing import Never

from cava.core.planning.application.handlers.plan_views import shopping_list_of, to_buy_plan_summary
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.application.queries.list_plans import BuyPlanSummary, ListPlans
from cava.core.shared_kernel.result import Ok, Result


class ListPlansHandler:
    def __init__(self, buy_plans: BuyPlanRepository, shopping_lists: ShoppingListRepository) -> None:
        self._buy_plans = buy_plans
        self._shopping_lists = shopping_lists

    def handle(self, request: ListPlans) -> Result[tuple[BuyPlanSummary, ...], Never]:
        return Ok(
            tuple(
                to_buy_plan_summary(plan, shopping_list_of(plan, self._shopping_lists).name)
                for plan in self._buy_plans.list_all()
            )
        )
