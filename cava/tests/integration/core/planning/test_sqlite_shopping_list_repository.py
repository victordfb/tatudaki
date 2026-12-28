from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.domain.shopping_list import (
    LineDraft,
    LineRejection,
    ShoppingList,
    ShoppingListId,
    UsefulExtraDraft,
)
from cava.core.planning.domain.values import PlanningMode
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Ok

CREATED_AT = datetime(2026, 12, 20, 14, 0, 30, 123456, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


def a_shopping_list() -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Office upgrade",
        PlanningMode.QUOTE,
        [
            LineDraft("Ryzen 5 7600", 3, ("ryzen-5-7600", "ryzen-5-7600x"), False, ("quote-17", "line-a")),
            LineDraft("B650 board", 1, ("asus-b650",), True, ()),
        ],
        CREATED_AT,
    )
    assert isinstance(created, Ok)
    return created.value


def test_a_saved_shopping_list_is_read_back_unchanged(engine: Engine) -> None:
    repository = SqliteShoppingListRepository(engine)
    shopping_list = a_shopping_list()

    repository.add(shopping_list)
    loaded = repository.get(shopping_list.shopping_list_id)

    assert loaded == shopping_list
    assert loaded is not None
    assert loaded.mode is PlanningMode.QUOTE
    assert loaded.lines[0].refs == ("quote-17", "line-a")
    assert loaded.lines[1].used_allowed is True


def test_the_creation_instant_comes_back_aware_in_the_business_time_zone(engine: Engine) -> None:
    repository = SqliteShoppingListRepository(engine)
    shopping_list = a_shopping_list()

    repository.add(shopping_list)
    loaded = repository.get(shopping_list.shopping_list_id)

    assert loaded is not None
    assert loaded.created_at == CREATED_AT.astimezone(UTC)
    assert loaded.created_at.tzinfo is BUSINESS_TIME_ZONE


def test_an_unknown_shopping_list_is_none(engine: Engine) -> None:
    assert SqliteShoppingListRepository(engine).get(ShoppingListId.new()) is None


def test_caps_and_useful_extras_are_read_back_unchanged(engine: Engine) -> None:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Office upgrade",
        PlanningMode.PURCHASE,
        [
            LineDraft("Fan", 2, ("fan",), False, (), 0),
            LineDraft("SSD", 1, ("ssd",), False, ()),
            LineDraft("Cabo", 1, ("cabo",), False, (), 4),
        ],
        CREATED_AT,
        useful_extras=[
            UsefulExtraDraft("Pasta térmica", ("pasta-z", "pasta-a")),
            UsefulExtraDraft("Abraçadeira", ("a",)),
        ],
    )
    assert isinstance(created, Ok)
    repository = SqliteShoppingListRepository(engine)

    repository.add(created.value)
    loaded = repository.get(created.value.shopping_list_id)

    assert loaded == created.value
    assert loaded is not None
    assert [line.extra_units_cap for line in loaded.lines] == [0, 1, 4]
    assert [extra.label for extra in loaded.useful_extras] == ["Pasta térmica", "Abraçadeira"]


@pytest.mark.parametrize("deadline", [date(2027, 1, 15), None])
def test_the_deadline_is_read_back_unchanged(engine: Engine, deadline: date | None) -> None:
    repository = SqliteShoppingListRepository(engine)
    shopping_list = replace(a_shopping_list(), deadline=deadline)

    repository.add(shopping_list)

    assert repository.get(shopping_list.shopping_list_id) == shopping_list


@pytest.mark.parametrize("rejection", LineRejection)
def test_a_rejected_line_is_read_back_unchanged(engine: Engine, rejection: LineRejection) -> None:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Office upgrade",
        PlanningMode.PURCHASE,
        [
            LineDraft("GPU", 2, (), True, ("ref-1", "ref-2"), rejection=rejection),
            LineDraft("SSD", 1, ("ssd",), False, ()),
        ],
        CREATED_AT,
    )
    assert isinstance(created, Ok)
    repository = SqliteShoppingListRepository(engine)

    repository.add(created.value)
    loaded = repository.get(created.value.shopping_list_id)

    assert loaded == created.value
    assert loaded is not None
    assert [line.rejection for line in loaded.lines] == [rejection, None]
