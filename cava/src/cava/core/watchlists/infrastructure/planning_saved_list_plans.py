from uuid import UUID

from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.application.queries.list_saved_shopping_lists import ListSavedShoppingLists
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.ports.saved_list_plans import PlanRecord, SavedListRef


class PlanningSavedListPlans:
    """The plans and the saved lists of the planning context, which decides what a saved list is."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def plans_of(self, shopping_list_id: UUID) -> tuple[PlanRecord, ...]:
        match self._mediator.send(ListPlans()):
            case Ok(summaries):
                own = [s for s in summaries if s.shopping_list_id == shopping_list_id]
                own.sort(key=lambda s: (s.created_at, s.buy_plan_id), reverse=True)
                return tuple(PlanRecord(s.buy_plan_id, s.created_at, s.is_complete, s.real_total) for s in own)
            case Err(error):
                raise RuntimeError(f"cannot read the plans: {error.message}")

    def saved_lists(self) -> tuple[SavedListRef, ...]:
        match self._mediator.send(ListSavedShoppingLists()):
            case Ok(views):
                return tuple(SavedListRef(view.shopping_list_id, view.name) for view in views)
            case Err(error):
                raise RuntimeError(f"cannot read the saved lists: {error.message}")
