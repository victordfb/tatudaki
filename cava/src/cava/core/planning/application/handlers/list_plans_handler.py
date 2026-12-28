from collections import defaultdict
from typing import Never

from cava.core.planning.application.handlers.plan_views import shopping_list_of, to_buy_plan_summary
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.application.queries.list_plans import BuyPlanSummary, ListPlans
from cava.core.planning.domain.buy_plan import BuyPlan
from cava.core.planning.domain.plan_versions import PlanHistory
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.shared_kernel.result import Ok, Result


class ListPlansHandler:
    def __init__(self, buy_plans: BuyPlanRepository, shopping_lists: ShoppingListRepository) -> None:
        self._buy_plans = buy_plans
        self._shopping_lists = shopping_lists

    def handle(self, request: ListPlans) -> Result[tuple[BuyPlanSummary, ...], Never]:
        plans = self._buy_plans.list_all()
        plans_by_list: defaultdict[ShoppingListId, list[BuyPlan]] = defaultdict(list)
        for plan in plans:
            plans_by_list[plan.shopping_list_id].append(plan)
        histories = {list_id: PlanHistory(list_plans) for list_id, list_plans in plans_by_list.items()}
        return Ok(
            tuple(
                to_buy_plan_summary(
                    plan, shopping_list_of(plan, self._shopping_lists).name, histories[plan.shopping_list_id]
                )
                for plan in plans
            )
        )
