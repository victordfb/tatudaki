"""`ListWatchlists` (A1.5) and the listener that connects the runs to the evaluator (A7.3)."""

from datetime import timedelta
from typing import Never
from uuid import UUID, uuid7

import pytest

from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Err, Ok, Result
from cava.core.watchlists.application.commands.evaluate_watchlist_alerts import (
    EvaluateWatchlistAlerts,
    ListOutcome,
    WatchlistAlertsEvaluated,
)
from cava.core.watchlists.application.handlers.list_watchlists_handler import ListWatchlistsHandler
from cava.core.watchlists.application.queries.list_watchlists import ListWatchlists, SavedListView, WatchlistItemView
from cava.core.watchlists.domain.list_reference import ReferenceKind
from cava.core.watchlists.infrastructure.in_memory import FakeAlertGateway
from cava.core.watchlists.infrastructure.watchlist_alert_listener import WatchlistAlertListener
from tests.monitoring_world import sao_paulo
from tests.watchlists_world import (
    LIST_ID,
    LIST_NAME,
    RTX,
    RTX_NAME,
    RUN,
    EvaluatorWorld,
    a_best_price,
    a_list_result,
    a_plan,
    a_point,
    a_run,
    days_before,
    money,
)

OTHER = UUID(int=7)
NOTHING = WatchlistAlertsEvaluated((), (), (), ())


def view_of(world: EvaluatorWorld) -> tuple[tuple[WatchlistItemView, ...], tuple[SavedListView, ...]]:
    handler = ListWatchlistsHandler(
        world.items, world.references, world.plans, world.plans, world.best, world.history, world.names, world.clock
    )
    result = handler.handle(ListWatchlists())
    assert isinstance(result, Ok)
    return result.value.items, result.value.saved_lists


class TestItems:
    def test_an_empty_watchlist_is_empty(self) -> None:
        assert view_of(EvaluatorWorld()) == ((), ())

    def test_an_item_shows_its_target_best_price_low_history_and_whether_it_is_below_target(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.best.prices[RTX] = a_best_price("3450.00", sao_paulo(28, 10), "Pichau")
        world.history.history[RTX] = (
            a_point("3600.00", days_before(RUN, 20)),
            a_point("3400.00", days_before(RUN, 5)),
        )

        [item], _ = view_of(world)

        assert item == WatchlistItemView(
            product_id=RTX,
            name=RTX_NAME,
            target_price=money("3500.00"),
            best_price=money("3450.00"),
            best_source="Pichau",
            best_seen_at=sao_paulo(28, 10),
            low_90_days=money("3400.00"),
            history_days=20,
            below_target=True,
        )

    def test_an_item_without_a_fresh_price_or_history_has_empty_fields(self) -> None:
        world = EvaluatorWorld()
        world.watch(target=None)

        [item], _ = view_of(world)

        assert (item.best_price, item.best_source, item.best_seen_at, item.low_90_days) == (None, None, None, None)
        assert (item.history_days, item.below_target, item.target_price) == (0, False, None)

    def test_a_price_exactly_at_the_target_is_not_below_it(self) -> None:
        world = EvaluatorWorld()
        world.watch(target="3500.00")
        world.price("3500.00")

        [item], _ = view_of(world)

        assert item.below_target is False

    def test_a_price_seen_right_now_is_part_of_the_history(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.history.history[RTX] = (a_point("3000.00", world.clock.now()),)

        [item], _ = view_of(world)

        assert item.low_90_days == money("3000.00")

    def test_history_older_than_ninety_days_is_not_shown(self) -> None:
        world = EvaluatorWorld()
        world.watch()
        world.history.history[RTX] = (a_point("1.00", world.clock.now() - timedelta(days=91)),)

        [item], _ = view_of(world)

        assert (item.low_90_days, item.history_days) == (None, 0)

    def test_an_unnamed_product_shows_its_id_and_the_items_come_oldest_first_then_by_id(self) -> None:
        world = EvaluatorWorld()
        world.watch(OTHER, added_at=sao_paulo(2, 8))
        world.watch(RTX, added_at=sao_paulo(1, 8))
        world.watch(UUID(int=3), added_at=sao_paulo(1, 8))

        items, _ = view_of(world)

        assert [item.product_id for item in items] == [UUID(int=3), RTX, OTHER]
        assert items[2].name == str(OTHER)


class TestSavedLists:
    def test_a_list_shows_the_reference_the_latest_complete_total_and_the_percent_below(self) -> None:
        world = EvaluatorWorld()
        world.saved_list(a_plan("9650.00", sao_paulo(28, 8)), a_plan("5000.00", sao_paulo(29, 8), complete=False))
        world.reference("10000.00", ReferenceKind.ALERTED)

        _, [saved] = view_of(world)

        assert (saved.shopping_list_id, saved.name, saved.reference_total) == (LIST_ID, LIST_NAME, money("10000.00"))
        assert (saved.reference_kind, saved.latest_total) == ("alerted", money("9650.00"))
        assert str(saved.percent_below_reference) == "3.5"

    def test_a_list_above_its_reference_shows_a_negative_percent(self) -> None:
        world = EvaluatorWorld()
        world.saved_list(a_plan("10100.00", sao_paulo(28, 8)))
        world.reference("10000.00", ReferenceKind.FIRST_PLAN)

        _, [saved] = view_of(world)

        assert str(saved.percent_below_reference) == "-1.0"
        assert saved.reference_kind == "first_plan"

    def test_a_list_without_reference_or_complete_plan_has_nothing_to_compare(self) -> None:
        world = EvaluatorWorld()
        world.saved_list(a_plan("1.00", sao_paulo(28, 8), complete=False))

        _, [saved] = view_of(world)

        assert (saved.reference_total, saved.reference_kind, saved.latest_total, saved.percent_below_reference) == (
            None,
            None,
            None,
            None,
        )

    def test_a_zero_reference_has_no_percent(self) -> None:
        world = EvaluatorWorld()
        world.saved_list(a_plan("0.00", sao_paulo(28, 8)))
        world.reference("0.00")

        _, [saved] = view_of(world)

        assert saved.percent_below_reference is None

    def test_the_lists_come_in_the_order_of_the_port(self) -> None:
        world = EvaluatorWorld()
        world.saved_list(a_plan("1.00", sao_paulo(28, 8)), list_id=OTHER)
        world.saved_list(a_plan("1.00", sao_paulo(28, 8)))

        _, saved = view_of(world)

        assert [s.shopping_list_id for s in saved] == [OTHER, LIST_ID]


class RecordingEvaluate:
    def __init__(self, answer: Result[WatchlistAlertsEvaluated, Never] | None = None) -> None:
        self.received: list[EvaluateWatchlistAlerts] = []
        self.answer = answer or Ok(NOTHING)

    def handle(self, request: EvaluateWatchlistAlerts) -> Result[WatchlistAlertsEvaluated, Never]:
        self.received.append(request)
        return self.answer


class TestListener:
    @pytest.mark.parametrize("status", ["completed", "partially_failed"])
    def test_a_run_with_new_data_evaluates_with_its_start_and_its_replanned_lists(self, status: str) -> None:
        evaluate = RecordingEvaluate()
        plan_id = uuid7()

        WatchlistAlertListener(evaluate).run_finished(
            a_run(
                status,
                a_list_result("replanned", LIST_ID, plan_id),
                a_list_result("failed", OTHER),
                a_list_result("not_run", UUID(int=8)),
            )
        )

        assert evaluate.received == [EvaluateWatchlistAlerts(RUN, (ListOutcome(LIST_ID, LIST_NAME, plan_id),))]

    @pytest.mark.parametrize("status", ["skipped", "failed", "running"])
    def test_a_run_without_new_data_evaluates_nothing(self, status: str) -> None:
        evaluate = RecordingEvaluate()

        WatchlistAlertListener(evaluate).run_finished(a_run(status, a_list_result("replanned", plan_id=uuid7())))

        assert evaluate.received == []

    def test_a_run_that_never_started_evaluates_nothing(self) -> None:
        evaluate = RecordingEvaluate()

        WatchlistAlertListener(evaluate).run_finished(a_run("completed", started=False))

        assert evaluate.received == []

    def test_a_replanned_list_without_a_plan_is_left_out(self) -> None:
        evaluate = RecordingEvaluate()

        WatchlistAlertListener(evaluate).run_finished(a_run("completed", a_list_result("replanned", plan_id=None)))

        assert evaluate.received == [EvaluateWatchlistAlerts(RUN, ())]

    def test_a_run_without_lists_still_evaluates_the_items(self) -> None:
        evaluate = RecordingEvaluate()

        WatchlistAlertListener(evaluate).run_finished(a_run("completed"))

        assert evaluate.received == [EvaluateWatchlistAlerts(RUN, ())]

    def test_an_impossible_error_answer_is_raised_so_the_composite_logs_it(self) -> None:
        evaluate = RecordingEvaluate(Err("boom"))  # type: ignore[arg-type]

        with pytest.raises(RuntimeError, match="unexpected failure"):
            WatchlistAlertListener(evaluate).run_finished(a_run("completed"))


def test_the_fake_gateway_keeps_one_open_alert_like_the_real_alerts() -> None:
    gateway = FakeAlertGateway()

    assert gateway.raise_alert("a", "s", "t", {}) == "raised"
    assert gateway.raise_alert("a", "s", "t", {}) == "suppressed"
    assert gateway.clear_alert("a", "s") is True
    assert gateway.clear_alert("a", "s") is False
    assert gateway.raise_alert("a", "s", "t", {}) == "raised"
    assert FakeClock(RUN).now() == RUN
