"""The `open_only` and `alert_type` arguments of `list_recent`, one contract for both repositories."""

from collections.abc import Callable
from datetime import timedelta
from pathlib import Path

import pytest

from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.application.ports.alert_repository import AlertRepository
from cava.core.alerts.domain.alert import AlertType
from cava.core.alerts.infrastructure.in_memory import InMemoryAlertRepository
from cava.core.alerts.infrastructure.persistence.sqlite_alert_repository import SqliteAlertRepository
from tests.alerts_world import NOW, an_alert

BELOW, LOW = AlertType.PRICE_BELOW_TARGET, AlertType.PRICE_90_DAY_LOW


def in_memory(_: Path) -> AlertRepository:
    return InMemoryAlertRepository()


def sqlite(folder: Path) -> AlertRepository:
    engine = create_database_engine(folder / "cava.db")
    upgrade_database(engine)
    return SqliteAlertRepository(engine)


@pytest.fixture(params=[in_memory, sqlite], ids=["in-memory", "sqlite"])
def repository(request: pytest.FixtureRequest, tmp_path: Path) -> AlertRepository:
    factory: Callable[[Path], AlertRepository] = request.param
    return factory(tmp_path)


def stored(repository: AlertRepository) -> None:
    repository.add_if_none_open(an_alert("a", BELOW, "t", now=NOW))
    repository.add_if_none_open(an_alert("a", LOW, "t", now=NOW + timedelta(minutes=1)))
    repository.add_if_none_open(an_alert("b", BELOW, "t", now=NOW + timedelta(minutes=2)))
    repository.add_if_none_open(an_alert("c", AlertType.CONNECTOR_FAILING, "t", now=NOW + timedelta(minutes=3)))
    assert repository.clear_open(BELOW, "b", NOW + timedelta(minutes=4))


def keys(repository: AlertRepository, **filters: object) -> list[tuple[str, str]]:
    alerts = repository.list_recent(**{"unseen_only": False, "limit": 100, **filters})  # type: ignore[arg-type]
    return [(a.type.value, a.subject) for a in alerts]


def test_without_filters_every_alert_comes_newest_first(repository: AlertRepository) -> None:
    stored(repository)

    assert keys(repository) == [
        ("connector_failing", "c"),
        ("price_below_target", "b"),
        ("price_90_day_low", "a"),
        ("price_below_target", "a"),
    ]


def test_open_only_drops_the_cleared_alerts(repository: AlertRepository) -> None:
    stored(repository)

    assert keys(repository, open_only=True) == [
        ("connector_failing", "c"),
        ("price_90_day_low", "a"),
        ("price_below_target", "a"),
    ]


def test_the_type_keeps_that_type_cleared_or_not(repository: AlertRepository) -> None:
    stored(repository)

    assert keys(repository, alert_type=BELOW) == [("price_below_target", "b"), ("price_below_target", "a")]
    assert keys(repository, alert_type=AlertType.LIST_CHEAPER) == []


def test_open_only_and_type_combine_and_a_cleared_alert_comes_back_as_a_new_open_one(
    repository: AlertRepository,
) -> None:
    stored(repository)
    assert repository.add_if_none_open(an_alert("b", BELOW, "t", now=NOW + timedelta(minutes=9)))

    assert keys(repository, open_only=True, alert_type=BELOW) == [
        ("price_below_target", "b"),
        ("price_below_target", "a"),
    ]


def test_the_limit_counts_after_the_filters(repository: AlertRepository) -> None:
    stored(repository)

    assert keys(repository, open_only=True, alert_type=BELOW, limit=1) == [("price_below_target", "a")]


def test_the_unseen_filter_still_combines(repository: AlertRepository) -> None:
    stored(repository)
    [first] = [a for a in repository.list_recent(False, 10, True, LOW)]
    repository.save_seen(first.seen(NOW + timedelta(hours=1)))

    assert keys(repository, unseen_only=True, alert_type=LOW) == []
