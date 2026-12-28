"""The `open_only` and `alert_type` filters of `ListAlerts` (M3-3) and the four new alert types."""

from datetime import timedelta

import pytest

from cava.core.alerts.application.commands.clear_alert import ClearAlert
from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.list_alerts_handler import ListAlertsHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.queries.list_alerts import InvalidAlertQuery, ListAlerts
from cava.core.alerts.domain.alert import AlertType, parse_alert_type
from cava.core.alerts.infrastructure.in_memory import InMemoryAlertRepository
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.domain.alert_kinds import (
    COUPON_LOWERS_LIST,
    ITEM_ALERT_KINDS,
    LIST_CHEAPER,
    PRICE_90_DAY_LOW,
    PRICE_BELOW_TARGET,
)
from tests.alerts_world import NOW


class Fixture:
    def __init__(self) -> None:
        self.clock = FakeClock(NOW)
        self.repository = InMemoryAlertRepository()
        self.raise_handler = RaiseAlertHandler(self.repository, (), self.clock)
        self.clear_handler = ClearAlertHandler(self.repository, self.clock)
        self.list_handler = ListAlertsHandler(self.repository)

    def raise_(self, alert_type: str, subject: str) -> None:
        self.clock.advance(timedelta(minutes=1))
        assert isinstance(self.raise_handler.handle(RaiseAlert(alert_type, subject, "title", {})), Ok)

    def clear(self, alert_type: str, subject: str) -> None:
        assert isinstance(self.clear_handler.handle(ClearAlert(alert_type, subject)), Ok)

    def subjects(self, **filters: object) -> list[str]:
        result = self.list_handler.handle(ListAlerts(**filters))  # type: ignore[arg-type]
        assert isinstance(result, Ok), result
        return [view.subject for view in result.value]


def test_the_four_new_types_are_alert_types_with_the_words_the_rules_use() -> None:
    assert AlertType.LIST_CHEAPER.value == LIST_CHEAPER == "list_cheaper"
    assert AlertType.PRICE_BELOW_TARGET.value == PRICE_BELOW_TARGET == "price_below_target"
    assert AlertType.PRICE_90_DAY_LOW.value == PRICE_90_DAY_LOW == "price_90_day_low"
    assert AlertType.COUPON_LOWERS_LIST.value == COUPON_LOWERS_LIST == "coupon_lowers_list"
    assert set(ITEM_ALERT_KINDS) == {PRICE_BELOW_TARGET, PRICE_90_DAY_LOW}
    for word in (LIST_CHEAPER, PRICE_BELOW_TARGET, PRICE_90_DAY_LOW, COUPON_LOWERS_LIST):
        assert parse_alert_type(word) is AlertType(word)


def test_the_connector_types_are_still_there() -> None:
    assert {"connector_failing", "connector_blocked"} <= {t.value for t in AlertType}


@pytest.mark.parametrize("word", [LIST_CHEAPER, PRICE_BELOW_TARGET, PRICE_90_DAY_LOW, COUPON_LOWERS_LIST])
def test_each_new_type_can_be_raised_and_cleared_through_the_alerts(word: str) -> None:
    fixture = Fixture()

    fixture.raise_(word, "subject")
    assert fixture.subjects(open_only=True, alert_type=word) == ["subject"]
    fixture.clear(word, "subject")

    assert fixture.subjects(open_only=True, alert_type=word) == []
    assert fixture.subjects(alert_type=word) == ["subject"]


def test_the_defaults_list_everything_open_or_cleared() -> None:
    fixture = Fixture()
    fixture.raise_("connector_failing", "a")
    fixture.raise_(PRICE_BELOW_TARGET, "b")
    fixture.clear(PRICE_BELOW_TARGET, "b")

    assert fixture.subjects() == ["b", "a"]


def test_open_only_leaves_out_the_cleared_alerts() -> None:
    fixture = Fixture()
    fixture.raise_(PRICE_BELOW_TARGET, "a")
    fixture.raise_(PRICE_BELOW_TARGET, "b")
    fixture.clear(PRICE_BELOW_TARGET, "a")

    assert fixture.subjects(open_only=True) == ["b"]


def test_the_type_filter_keeps_only_that_type() -> None:
    fixture = Fixture()
    fixture.raise_(PRICE_BELOW_TARGET, "a")
    fixture.raise_(PRICE_90_DAY_LOW, "a")
    fixture.raise_(LIST_CHEAPER, "c")

    assert fixture.subjects(alert_type=PRICE_90_DAY_LOW) == ["a"]
    assert fixture.subjects(alert_type=LIST_CHEAPER) == ["c"]
    assert fixture.subjects(alert_type=COUPON_LOWERS_LIST) == []


def test_the_filters_combine_with_unseen_only_and_the_limit() -> None:
    fixture = Fixture()
    for subject in ("a", "b", "c"):
        fixture.raise_(PRICE_BELOW_TARGET, subject)
    fixture.clear(PRICE_BELOW_TARGET, "c")

    assert fixture.subjects(open_only=True, alert_type=PRICE_BELOW_TARGET, limit=1) == ["b"]
    assert fixture.subjects(open_only=True, alert_type=PRICE_BELOW_TARGET, unseen_only=True) == ["b", "a"]


def test_the_limit_applies_after_the_filters() -> None:
    fixture = Fixture()
    fixture.raise_(PRICE_BELOW_TARGET, "old")
    for index in range(3):
        fixture.raise_("connector_failing", f"newer-{index}")

    assert fixture.subjects(alert_type=PRICE_BELOW_TARGET, limit=1) == ["old"]


def test_an_unknown_type_is_an_invalid_query() -> None:
    result = ListAlertsHandler(InMemoryAlertRepository()).handle(ListAlerts(alert_type="nonsense"))

    assert result == Err(InvalidAlertQuery(("unknown alert type 'nonsense'",)))


def test_the_limit_is_still_checked_before_the_type() -> None:
    result = ListAlertsHandler(InMemoryAlertRepository()).handle(ListAlerts(limit=0, alert_type="nonsense"))

    assert result == Err(InvalidAlertQuery(("the limit must be at least 1, got 0",)))
