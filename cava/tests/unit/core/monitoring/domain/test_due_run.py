from datetime import datetime, time

import pytest

from cava.core.monitoring.domain.due_run import DueRun, decide_due_run
from cava.core.monitoring.domain.schedule import RunTimes, Trigger
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

TIMES = RunTimes.default()


def at(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=BUSINESS_TIME_ZONE)


def test_the_app_starting_after_a_run_time_that_passed_since_the_last_completed_run_catches_up_once() -> None:
    due = decide_due_run(TIMES, at(27, 15, 30), at(27, 11), at(27, 11), starting=True)

    assert due == DueRun(Trigger.CATCH_UP, at(27, 15, 30))


def test_starting_at_seven_after_the_twenty_hour_run_needs_no_catch_up() -> None:
    assert decide_due_run(TIMES, at(28, 7), at(27, 20), at(27, 20), starting=True) is None


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        (at(27, 12, 59), None),
        (at(27, 13, 59, 59), None),
        (at(27, 14), DueRun(Trigger.CATCH_UP, at(27, 14))),
        (at(27, 14, 0, 1), DueRun(Trigger.CATCH_UP, at(27, 14, 0, 1))),
    ],
)
def test_the_catch_up_boundary_is_the_run_time_itself(now: datetime, expected: DueRun | None) -> None:
    assert decide_due_run(TIMES, now, at(27, 11), at(27, 11), starting=True) == expected


def test_a_run_that_began_exactly_on_a_run_time_does_not_count_that_time_as_missed() -> None:
    assert decide_due_run(TIMES, at(27, 13), at(27, 11), at(27, 11), starting=True) is None


def test_with_no_completed_run_the_app_starting_is_due() -> None:
    assert decide_due_run(TIMES, at(27, 9), None, None, starting=True) == DueRun(Trigger.CATCH_UP, at(27, 9))


def test_starting_with_runs_in_the_history_but_none_completed_is_due() -> None:
    assert decide_due_run(TIMES, at(27, 9), at(27, 8), None, starting=True) == DueRun(Trigger.CATCH_UP, at(27, 9))


def test_several_missed_run_times_on_start_are_one_run() -> None:
    due = decide_due_run(TIMES, at(27, 21), at(27, 8), at(27, 8), starting=True)

    assert due == DueRun(Trigger.CATCH_UP, at(27, 21))


def test_a_tick_that_is_not_the_start_with_no_history_starts_nothing() -> None:
    assert decide_due_run(TIMES, at(27, 15), None, None, starting=False) is None


def test_a_tick_before_the_next_slot_starts_nothing() -> None:
    assert decide_due_run(TIMES, at(27, 13, 59, 59), at(27, 11), at(27, 11), starting=False) is None


def test_a_tick_on_the_slot_starts_a_scheduled_run_due_at_the_slot() -> None:
    due = decide_due_run(TIMES, at(27, 14, 0, 20), at(27, 11), at(27, 11), starting=False)

    assert due == DueRun(Trigger.SCHEDULED, at(27, 14))


def test_several_pending_slots_are_one_catch_up_run_due_now() -> None:
    due = decide_due_run(TIMES, at(27, 17, 10), at(27, 11), at(27, 11), starting=False)

    assert due == DueRun(Trigger.CATCH_UP, at(27, 17, 10))


def test_after_a_catch_up_the_slots_already_passed_start_nothing() -> None:
    cursor = at(27, 15, 30)  # the catch-up run is due when it was asked for

    assert decide_due_run(TIMES, at(27, 15, 31), cursor, at(27, 15, 30), starting=False) is None
    assert decide_due_run(TIMES, at(27, 17, 0, 5), cursor, at(27, 15, 30), starting=False) == DueRun(
        Trigger.SCHEDULED, at(27, 17)
    )


def test_a_slot_at_the_cursor_is_not_started_again() -> None:
    assert decide_due_run(TIMES, at(27, 14, 10), at(27, 14), at(27, 11), starting=False) is None


def test_a_cursor_after_now_means_the_clock_went_backwards_and_nothing_starts() -> None:
    assert decide_due_run(TIMES, at(27, 9), at(27, 14), at(27, 11), starting=False) is None


def test_the_catch_up_considers_the_run_times_of_a_custom_schedule() -> None:
    times = RunTimes((time(9, 30), time(21)))

    assert decide_due_run(times, at(27, 9, 29), at(27, 9), at(27, 8), starting=True) is None
    assert decide_due_run(times, at(27, 9, 30), at(27, 9), at(27, 8), starting=True) == DueRun(
        Trigger.CATCH_UP, at(27, 9, 30)
    )
