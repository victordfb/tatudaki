from cava.core.monitoring.application.ports.monitored_scope import SavedList
from cava.core.monitoring.domain.monitoring_run import ListResult
from cava.core.planning.application.commands.create_buy_plan import MissingShippingFees, PlanningFailed
from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ReplanShoppingListError,
    ShoppingListNotReplannable,
    ShoppingListReplanned,
    UnknownShoppingList,
)
from cava.core.shared_kernel.messaging import RequestHandler
from cava.core.shared_kernel.result import Err, Ok


class PlanningListReplanner:
    """Translates between monitoring and the planning context, which holds the rules."""

    def __init__(
        self, replan_shopping_list: RequestHandler[ReplanShoppingList, ShoppingListReplanned, ReplanShoppingListError]
    ) -> None:
        self._replan_shopping_list = replan_shopping_list

    def replan(self, saved_list: SavedList) -> ListResult:
        match self._replan_shopping_list.handle(ReplanShoppingList(saved_list.shopping_list_id)):
            case Ok(replanned):
                return ListResult.replanned(
                    saved_list.shopping_list_id,
                    saved_list.name,
                    replanned.buy_plan_id,
                    replanned.real_total,
                    is_complete=replanned.is_complete,
                )
            case Err(error):
                return ListResult.failed(saved_list.shopping_list_id, saved_list.name, _kind_of(error), error.message)


def _kind_of(error: ReplanShoppingListError) -> str:
    match error:
        case UnknownShoppingList():
            return "unknown_shopping_list"
        case ShoppingListNotReplannable():
            return "not_replannable"
        case MissingShippingFees():
            return "missing_shipping_fees"
        case PlanningFailed():
            return "planning_failed"
