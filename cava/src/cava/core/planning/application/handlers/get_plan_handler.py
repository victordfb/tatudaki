from cava.core.planning.application.handlers.plan_views import shopping_list_of, to_buy_plan_view
from cava.core.planning.application.ports.buy_plan_repository import BuyPlanRepository
from cava.core.planning.application.ports.shopping_list_repository import ShoppingListRepository
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan, PlanNotFound
from cava.core.planning.domain.buy_plan import BuyPlanId
from cava.core.planning.domain.plan_versions import PlanHistory
from cava.core.shared_kernel.result import Err, Ok, Result


class GetPlanHandler:
    def __init__(self, buy_plans: BuyPlanRepository, shopping_lists: ShoppingListRepository) -> None:
        self._buy_plans = buy_plans
        self._shopping_lists = shopping_lists

    def handle(self, request: GetPlan) -> Result[BuyPlanView, PlanNotFound]:
        plan = self._buy_plans.get(BuyPlanId(request.buy_plan_id))
        if plan is None:
            return Err(PlanNotFound(request.buy_plan_id))
        history = PlanHistory(self._buy_plans.list_for(plan.shopping_list_id))
        return Ok(to_buy_plan_view(plan, shopping_list_of(plan, self._shopping_lists).name, history))
