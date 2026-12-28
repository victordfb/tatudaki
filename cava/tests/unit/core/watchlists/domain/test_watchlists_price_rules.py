from datetime import timedelta
from typing import ClassVar

import pytest

from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.alert_thresholds import DEFAULT_THRESHOLDS, AlertThresholds
from cava.core.watchlists.domain.price_rules import (
    AlertDecision,
    HistoryPoint,
    below_target,
    history_span_days,
    low_alert_state,
    lowest_before,
)
from tests.monitoring_world import sao_paulo
from tests.watchlists_world import a_point, days_before, money

RUN = sao_paulo(28, 11)
FOURTEEN_DAYS = timedelta(days=14)


def state(price: str | None, history: list[HistoryPoint], *, is_open: bool = False) -> AlertDecision:
    return low_alert_state(None if price is None else money(price), history, RUN, DEFAULT_THRESHOLDS, is_open)


class TestBelowTarget:
    def test_strictly_below_the_target_is_below(self) -> None:
        assert below_target(money("3499.90"), money("3500.00")) is True

    def test_exactly_the_target_is_not_below(self) -> None:
        assert below_target(money("3500.00"), money("3500.00")) is False

    def test_above_the_target_is_not_below(self) -> None:
        assert below_target(money("3500.01"), money("3500.00")) is False

    def test_an_item_without_a_target_is_never_below(self) -> None:
        assert below_target(money("0.01"), None) is False


class TestHistorySpan:
    def test_no_history_is_zero_days(self) -> None:
        assert history_span_days([], RUN, DEFAULT_THRESHOLDS) == 0

    def test_the_span_is_whole_days_from_the_oldest_price_to_the_run_start(self) -> None:
        history = [a_point("10.00", days_before(RUN, 10, 5)), a_point("9.00", days_before(RUN, 2))]

        assert history_span_days(history, RUN, DEFAULT_THRESHOLDS) == 10

    def test_the_prices_of_the_run_itself_are_not_history(self) -> None:
        assert (
            history_span_days(
                [a_point("10.00", RUN), a_point("9.00", RUN + timedelta(hours=1))], RUN, DEFAULT_THRESHOLDS
            )
            == 0
        )

    def test_a_price_older_than_the_window_is_not_history(self) -> None:
        history = [a_point("10.00", days_before(RUN, 91)), a_point("11.00", days_before(RUN, 20))]

        assert history_span_days(history, RUN, DEFAULT_THRESHOLDS) == 20

    def test_a_price_exactly_at_the_window_edge_counts(self) -> None:
        assert history_span_days([a_point("10.00", days_before(RUN, 90))], RUN, DEFAULT_THRESHOLDS) == 90


class TestLowestBefore:
    def test_the_lowest_price_before_the_run(self) -> None:
        history = [a_point("12.00", days_before(RUN, 20)), a_point("11.00", days_before(RUN, 5)), a_point("9.00", RUN)]

        assert lowest_before(history, RUN, DEFAULT_THRESHOLDS) == money("11.00")

    def test_no_price_before_the_run_is_none(self) -> None:
        assert lowest_before([a_point("9.00", RUN)], RUN, DEFAULT_THRESHOLDS) is None
        assert lowest_before([], RUN, DEFAULT_THRESHOLDS) is None

    def test_a_price_older_than_the_window_is_ignored_and_the_edge_is_kept(self) -> None:
        old = a_point("1.00", days_before(RUN, 90) - timedelta(microseconds=1))
        edge = a_point("2.00", days_before(RUN, 90))

        assert lowest_before([old, edge], RUN, DEFAULT_THRESHOLDS) == money("2.00")


class TestNewLow:
    def test_ten_days_of_history_never_raises_even_at_the_lowest_price_ever(self) -> None:
        assert state("90.00", [a_point("100.00", days_before(RUN, 10))]) is AlertDecision.NONE

    def test_a_missing_fresh_price_decides_nothing(self) -> None:
        assert state(None, [a_point("100.00", days_before(RUN, 30))]) is AlertDecision.NONE
        assert state(None, [a_point("100.00", days_before(RUN, 30))], is_open=True) is AlertDecision.NONE

    def test_exactly_fourteen_days_of_history_raises(self) -> None:
        assert state("90.00", [a_point("100.00", RUN - FOURTEEN_DAYS)]) is AlertDecision.RAISE

    def test_one_microsecond_short_of_fourteen_days_does_not_raise(self) -> None:
        history = [a_point("100.00", RUN - FOURTEEN_DAYS + timedelta(microseconds=1))]

        assert state("90.00", history) is AlertDecision.NONE

    def test_thirteen_days_and_twenty_three_hours_does_not_raise(self) -> None:
        assert state("90.00", [a_point("100.00", days_before(RUN, 13, 23))]) is AlertDecision.NONE

    def test_the_price_must_be_strictly_below_the_previous_low(self) -> None:
        history = [a_point("100.00", days_before(RUN, 30)), a_point("90.00", days_before(RUN, 20))]

        assert state("90.00", history) is AlertDecision.NONE
        assert state("90.01", history) is AlertDecision.NONE
        assert state("89.99", history) is AlertDecision.RAISE

    def test_the_previous_low_is_the_lowest_of_the_window_not_the_oldest_price(self) -> None:
        history = [a_point("100.00", days_before(RUN, 30)), a_point("80.00", days_before(RUN, 3))]

        assert state("85.00", history) is AlertDecision.NONE

    def test_no_history_at_all_does_not_raise(self) -> None:
        assert state("1.00", []) is AlertDecision.NONE

    def test_history_older_than_ninety_days_is_not_a_low_and_not_history(self) -> None:
        only_old = [a_point("50.00", days_before(RUN, 91))]
        old_and_recent = [*only_old, a_point("100.00", days_before(RUN, 10))]

        assert state("90.00", only_old) is AlertDecision.NONE
        assert (
            state("90.00", old_and_recent) is AlertDecision.NONE
        )  # only 10 days of history and 50 is out of the window

    def test_a_price_at_the_ninety_day_edge_is_a_low_to_beat_and_history_enough(self) -> None:
        history = [a_point("100.00", days_before(RUN, 90))]

        assert state("99.99", history) is AlertDecision.RAISE
        assert state("100.00", history) is AlertDecision.NONE

    def test_the_prices_of_the_run_do_not_count_as_the_previous_low(self) -> None:
        history = [a_point("100.00", days_before(RUN, 20)), a_point("90.00", RUN + timedelta(minutes=5))]

        assert state("90.00", history) is AlertDecision.RAISE

    def test_the_thresholds_are_parameters(self) -> None:
        thresholds = AlertThresholds(low_window_days=30, low_min_history_days=7)
        history = [a_point("100.00", days_before(RUN, 8)), a_point("50.00", days_before(RUN, 31))]

        assert low_alert_state(money("90.00"), history, RUN, thresholds, False) is AlertDecision.RAISE
        assert low_alert_state(money("90.00"), history, RUN, DEFAULT_THRESHOLDS, False) is AlertDecision.NONE


class TestOpenAlert:
    HISTORY: ClassVar[list[HistoryPoint]] = [a_point("100.00", days_before(RUN, 30)), a_point("90.00", RUN)]

    def test_it_stays_while_the_price_is_the_lowest_on_record_including_the_run(self) -> None:
        assert state("90.00", self.HISTORY, is_open=True) is AlertDecision.KEEP

    def test_it_stays_when_the_price_is_below_the_lowest_on_record(self) -> None:
        assert state("85.00", self.HISTORY, is_open=True) is AlertDecision.KEEP

    def test_it_is_cleared_when_a_fresh_price_is_above_the_lowest_on_record(self) -> None:
        assert state("90.01", self.HISTORY, is_open=True) is AlertDecision.CLEAR

    def test_it_is_cleared_when_the_window_loses_the_low_and_the_price_is_higher(self) -> None:
        history = [a_point("100.00", days_before(RUN, 30)), a_point("80.00", days_before(RUN, 20))]

        assert state("95.00", history, is_open=True) is AlertDecision.CLEAR

    def test_an_open_alert_without_any_history_stays_for_the_fresh_price(self) -> None:
        assert state("90.00", [], is_open=True) is AlertDecision.KEEP

    def test_it_does_not_need_the_minimum_history_to_stay(self) -> None:
        assert state("90.00", [a_point("90.00", days_before(RUN, 1))], is_open=True) is AlertDecision.KEEP

    def test_a_low_older_than_the_window_does_not_keep_it(self) -> None:
        history = [a_point("10.00", days_before(RUN, 95)), a_point("100.00", days_before(RUN, 5))]

        assert state("100.00", history, is_open=True) is AlertDecision.KEEP


def test_a_money_price_is_exact() -> None:
    history = [a_point("3500.00", days_before(RUN, 20))]

    assert low_alert_state(Money.of("3499.99"), history, RUN, DEFAULT_THRESHOLDS, False) is AlertDecision.RAISE


@pytest.mark.parametrize("decision", list(AlertDecision))
def test_the_decisions_are_words(decision: AlertDecision) -> None:
    assert decision.value == decision.name.lower()
