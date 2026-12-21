from sqlalchemy import Engine

from cava.app.mediation import MediatrMediator
from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan
from cava.core.planning.application.handlers.create_buy_plan_handler import CreateBuyPlanHandler
from cava.core.planning.application.handlers.get_plan_handler import GetPlanHandler
from cava.core.planning.application.handlers.list_plans_handler import ListPlansHandler
from cava.core.planning.application.ports.cashback_catalog import CashbackCatalog
from cava.core.planning.application.ports.coupon_catalog import CouponCatalog
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import (
    SqliteShoppingListRepository,
)
from cava.core.planning.infrastructure.solver.highs_plan_solver import HighsPlanSolver
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.messaging import Mediator


def build_mediator(
    *,
    engine: Engine,
    clock: Clock,
    offer_catalog: OfferCatalog,
    coupon_catalog: CouponCatalog,
    cashback_catalog: CashbackCatalog,
) -> Mediator:
    mediator = MediatrMediator()
    # Each bounded context registers its handlers here as it arrives.
    _register_buy_planning(mediator, engine, clock, offer_catalog, coupon_catalog, cashback_catalog)
    return mediator


def _register_buy_planning(
    mediator: MediatrMediator,
    engine: Engine,
    clock: Clock,
    offer_catalog: OfferCatalog,
    coupon_catalog: CouponCatalog,
    cashback_catalog: CashbackCatalog,
) -> None:
    shopping_lists = SqliteShoppingListRepository(engine)
    buy_plans = SqliteBuyPlanRepository(engine)
    mediator.register(
        CreateBuyPlan,
        CreateBuyPlanHandler(
            shopping_lists, buy_plans, offer_catalog, coupon_catalog, cashback_catalog, HighsPlanSolver(), clock
        ),
    )
    mediator.register(ListPlans, ListPlansHandler(buy_plans, shopping_lists))
    mediator.register(GetPlan, GetPlanHandler(buy_plans, shopping_lists))
