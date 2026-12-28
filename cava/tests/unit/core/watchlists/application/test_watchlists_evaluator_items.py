"""The item rules of the evaluator: below target (R3), the 90-day low (R4) and the clearing of both."""

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from uuid import UUID

import pytest

from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import AlertAction
from cava.core.watchlists.domain.price_rules import HistoryPoint
from cava.core.watchlists.infrastructure.in_memory import FakePriceHistory
from tests.monitoring_world import sao_paulo
from tests.watchlists_world import RTX, RTX_NAME, RUN, EvaluatorWorld, a_point, days_before, money

BELOW = "price_below_target"
LOW = "price_90_day_low"
SUBJECT = str(RTX)
OTHER = UUID(int=7)


class TestBelowTarget:
    def test_a_price_below_the_target_raises_one_alert_and_the_next_run_does_not_raise_another(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3499.90", seen_at=sao_paulo(28, 8))
        first = world.evaluate(run_started_at=sao_paulo(28, 8))

        world.clock.set(sao_paulo(28, 11))
        world.price("3450.00", seen_at=sao_paulo(28, 11))
        second = world.evaluate(run_started_at=sao_paulo(28, 11))

        assert first.raised == (AlertAction(BELOW, SUBJECT),)
        assert (second.raised, second.suppressed) == ((), (AlertAction(BELOW, SUBJECT),))
        assert len(world.alerts.raised) == 1
        assert world.alerts.open_subjects(BELOW) == (SUBJECT,)

    def test_the_alert_title_and_payload(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3499.90")

        world.evaluate()

        [(alert_type, subject, title, payload)] = world.alerts.raised
        assert (alert_type, subject) == (BELOW, SUBJECT)
        assert title == f"{RTX_NAME}: abaixo do preço-alvo (R$ 3.499,90)"
        assert payload == {
            "product": SUBJECT,
            "name": RTX_NAME,
            "price": "3499.90",
            "target": "3500.00",
            "source": "Kabum",
        }

    def test_exactly_the_target_raises_nothing(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3500.00")

        assert world.evaluate().raised == ()

    def test_a_price_above_the_target_clears_the_open_alert_and_a_later_drop_raises_a_new_one(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3400.00")
        world.evaluate()

        world.price("3500.00")
        cleared = world.evaluate()
        world.price("3300.00")
        raised_again = world.evaluate()

        assert cleared.cleared == (AlertAction(BELOW, SUBJECT),)
        assert raised_again.raised == (AlertAction(BELOW, SUBJECT),)
        assert len(world.alerts.raised) == 2

    def test_no_fresh_price_neither_raises_nor_clears(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3400.00")
        world.evaluate()

        world.no_price()
        report = world.evaluate()

        assert (report.raised, report.suppressed, report.cleared) == ((), (), ())
        assert report.skipped == (f"product {RTX}: no fresh price",)
        assert world.alerts.open_subjects(BELOW) == (SUBJECT,)

    def test_an_item_without_target_never_raises_the_alert(self) -> None:
        world = EvaluatorWorld()
        world.watch(target=None)
        world.price("0.01")

        assert [a for a in world.evaluate().raised if a.alert_type == BELOW] == []

    def test_an_item_whose_target_was_cleared_loses_its_open_alert_with_a_fresh_price(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3400.00")
        world.evaluate()
        world.items.set_target(RTX, None)

        report = world.evaluate()

        assert report.cleared == (AlertAction(BELOW, SUBJECT),)

    def test_a_raised_target_that_the_price_no_longer_beats_clears_the_alert(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3400.00")
        world.evaluate()
        world.items.set_target(RTX, money("3000.00"))

        assert world.evaluate().cleared == (AlertAction(BELOW, SUBJECT),)

    def test_a_product_without_a_name_is_skipped_with_a_warning(self, caplog: pytest.LogCaptureFixture) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("1.00")
        world.names.names.clear()

        with caplog.at_level(logging.WARNING):
            report = world.evaluate()

        assert report.raised == ()
        assert report.skipped == (f"product {RTX}: unknown product",)
        assert any("unknown" in record.getMessage() for record in caplog.records)

    def test_an_empty_watchlist_asks_nothing_of_the_ports(self, monkeypatch: pytest.MonkeyPatch) -> None:
        world = EvaluatorWorld()
        monkeypatch.setattr(world.best, "best_for", _boom)
        monkeypatch.setattr(world.history, "points", _boom)

        assert world.evaluate().skipped == ()

    def test_one_item_failing_does_not_stop_the_others(self, caplog: pytest.LogCaptureFixture) -> None:
        world = EvaluatorWorld()
        world.names.names[OTHER] = "RX 9070"
        world.watch(RTX, target="3500.00", added_at=sao_paulo(1, 8))
        world.watch(OTHER, target="4000.00", added_at=sao_paulo(2, 8))
        world.price("3400.00")
        world.price("3900.00", product_id=OTHER)
        world.alerts.failing.add((BELOW, SUBJECT))

        with caplog.at_level(logging.ERROR):
            report = world.evaluate()

        assert report.raised == (AlertAction(BELOW, str(OTHER)),)
        assert report.skipped == (f"product {RTX}: failed",)
        assert any("Could not evaluate the alerts of the product" in r.getMessage() for r in caplog.records)

    def test_the_watchlist_failing_as_a_whole_is_logged_and_reported(
        self, caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        monkeypatch.setattr(world.best, "best_for", _boom)

        with caplog.at_level(logging.ERROR):
            report = world.evaluate()

        assert report.skipped == ("watchlist: failed",)

    def test_the_best_price_is_asked_at_the_clock_and_the_history_up_to_just_after_it(self) -> None:
        asked: list[tuple[datetime, datetime]] = []

        class Spy(FakePriceHistory):
            def points(
                self, product_ids: frozenset[UUID], since: datetime, before: datetime
            ) -> Mapping[UUID, tuple[HistoryPoint, ...]]:
                asked.append((since, before))
                return super().points(product_ids, since, before)

        world = EvaluatorWorld()
        world.history = Spy()
        world.watch(target="3500.00")
        world.price("3400.00")
        world.clock.set(sao_paulo(28, 12))

        world.evaluate(run_started_at=RUN)

        assert asked == [(RUN - timedelta(days=90), sao_paulo(28, 12) + timedelta(microseconds=1))]


class TestNinetyDayLow:
    def test_ten_days_of_history_at_the_lowest_price_raises_nothing(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("3000.00")
        world.history.history[RTX] = (a_point("3500.00", days_before(RUN, 10)),)

        report = world.evaluate()

        assert [a for a in report.raised if a.alert_type == LOW] == []

    def test_fourteen_days_of_history_and_a_lower_price_raises_the_alert(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("3450.00")
        world.history.history[RTX] = (
            a_point("3600.00", days_before(RUN, 14)),
            a_point("3500.00", days_before(RUN, 3)),
        )

        report = world.evaluate()

        assert report.raised == (AlertAction(LOW, SUBJECT),)
        [(alert_type, subject, title, payload)] = world.alerts.raised
        assert (alert_type, subject) == (LOW, SUBJECT)
        assert title == f"{RTX_NAME}: menor preço dos últimos 90 dias (R$ 3.450,00)"
        assert payload == {
            "product": SUBJECT,
            "name": RTX_NAME,
            "price": "3450.00",
            "previous_low": "3500.00",
            "history_days": 14,
        }

    def test_a_price_equal_to_the_previous_low_raises_nothing(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("3500.00")
        world.history.history[RTX] = (a_point("3500.00", days_before(RUN, 20)),)

        assert world.evaluate().raised == ()

    def test_history_older_than_ninety_days_is_ignored(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("3000.00")
        world.history.history[RTX] = (a_point("4000.00", days_before(RUN, 91)),)

        assert world.evaluate().raised == ()

    def test_a_second_run_with_the_same_low_does_not_raise_again(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("3450.00")
        world.history.history[RTX] = (a_point("3600.00", days_before(RUN, 20)),)
        world.evaluate()

        world.history.history[RTX] += (a_point("3450.00", RUN),)
        report = world.evaluate()

        assert report.raised == ()
        assert len(world.alerts.raised) == 1
        assert world.alerts.open_subjects(LOW) == (SUBJECT,)

    def test_the_alert_stays_while_the_price_is_the_lowest_on_record_and_clears_when_it_rises(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("3450.00")
        world.history.history[RTX] = (a_point("3600.00", days_before(RUN, 20)), a_point("3450.00", RUN))
        world.alerts.open[(LOW, SUBJECT)] = ("old", {})

        kept = world.evaluate()
        world.price("3451.00")
        cleared = world.evaluate()

        assert kept.cleared == ()
        assert cleared.cleared == (AlertAction(LOW, SUBJECT),)

    def test_no_fresh_price_does_not_clear_an_open_low_alert(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.history.history[RTX] = (a_point("3600.00", days_before(RUN, 20)),)
        world.alerts.open[(LOW, SUBJECT)] = ("old", {})

        report = world.evaluate()

        assert report.cleared == ()
        assert world.alerts.open_subjects(LOW) == (SUBJECT,)

    def test_an_item_without_history_raises_no_low(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("1.00")

        assert world.evaluate().raised == ()

    def test_the_history_of_another_product_is_not_used(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.price("3450.00")
        world.history.history[OTHER] = (a_point("9999.00", days_before(RUN, 30)),)

        assert world.evaluate().raised == ()

    def test_below_target_and_low_alerts_are_separate_and_both_can_be_raised(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3400.00")
        world.history.history[RTX] = (a_point("3600.00", days_before(RUN, 20)),)

        report = world.evaluate()

        assert [a.alert_type for a in report.raised] == [BELOW, LOW]


def _boom(*args: object, **kwargs: object) -> None:
    raise RuntimeError("the port is down")
