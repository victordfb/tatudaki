from dataclasses import dataclass
from pathlib import Path
from typing import Never
from uuid import uuid7

import pytest

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.application.queries.get_plan import GetPlan, PlanNotFound
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.infrastructure.in_memory import InMemoryOfferCatalog
from cava.core.shared_kernel.clock import SaoPauloClock
from cava.core.shared_kernel.messaging import Mediator, NoHandlerRegistered, Query
from cava.core.shared_kernel.result import Err, Ok


@dataclass(frozen=True, slots=True)
class NobodyHandlesThisQuery(Query[str, Never]):
    pass


@pytest.fixture
def mediator(tmp_path: Path) -> Mediator:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return build_mediator(engine=engine, clock=SaoPauloClock(), offer_catalog=InMemoryOfferCatalog((), ()))


def test_build_mediator_returns_a_working_mediator(mediator: Mediator) -> None:
    assert mediator.send(NobodyHandlesThisQuery()) == Err(NoHandlerRegistered(NobodyHandlesThisQuery))


def test_list_plans_is_registered(mediator: Mediator) -> None:
    assert mediator.send(ListPlans()) == Ok(())


def test_get_plan_is_registered(mediator: Mediator) -> None:
    buy_plan_id = uuid7()

    assert mediator.send(GetPlan(buy_plan_id)) == Err(PlanNotFound(buy_plan_id))
