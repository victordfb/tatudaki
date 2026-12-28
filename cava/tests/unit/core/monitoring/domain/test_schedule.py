from datetime import UTC, datetime, time, timedelta

import pytest

from cava.core.monitoring.domain.schedule import RunTimes, Trigger
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE


def at(day: int, hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, second, tzinfo=BUSINESS_TIME_ZONE)


def test_the_default_run_times_are_eight_eleven_fourteen_seventeen_and_twenty() -> None:
    assert RunTimes.default().times == (time(8), time(11), time(14), time(17), time(20))


def test_run_times_are_sorted() -> None:
    assert RunTimes((time(21), time(9, 30))).times == (time(9, 30), time(21))


@pytest.mark.parametrize(
    ("times", "reason"),
    [
        ((), "at least one"),
        ((time(8), time(8)), "twice"),
        ((time(8, tzinfo=UTC),), "without a time zone"),
    ],
)
def test_invalid_run_times_are_refused(times: tuple[time, ...], reason: str) -> None:
    with pytest.raises(ValueError, match=reason):
        RunTimes(times)


def test_the_triggers_are_scheduled_catch_up_and_manual() -> None:
    assert [trigger.value for trigger in Trigger] == ["scheduled", "catch_up", "manual"]


def test_the_slots_in_one_day_are_returned_in_order() -> None:
    slots = RunTimes.default().slots_between(at(27, 7), at(27, 21))

    assert slots == (at(27, 8), at(27, 11), at(27, 14), at(27, 17), at(27, 20))


def test_the_slots_are_aware_in_the_business_time_zone() -> None:
    [slot] = RunTimes((time(9),)).slots_between(at(27, 8), at(27, 10))

    assert slot.tzinfo is BUSINESS_TIME_ZONE
    assert slot.utcoffset() == timedelta(hours=-3)


def test_the_slots_across_midnight_come_from_both_days() -> None:
    slots = RunTimes.default().slots_between(at(27, 19), at(28, 9))

    assert slots == (at(27, 20), at(28, 8))


def test_the_slots_across_several_days_are_all_returned() -> None:
    slots = RunTimes((time(8),)).slots_between(at(25, 9), at(28, 9))

    assert slots == (at(26, 8), at(27, 8), at(28, 8))


def test_the_interval_is_open_at_the_start_and_closed_at_the_end() -> None:
    times = RunTimes((time(14),))

    assert times.slots_between(at(27, 14), at(27, 18)) == ()
    assert times.slots_between(at(27, 13), at(27, 14)) == (at(27, 14),)
    assert times.slots_between(at(27, 13, 59, 59), at(27, 14)) == (at(27, 14),)
    assert times.slots_between(at(27, 13), at(27, 13, 59, 59)) == ()


def test_an_empty_or_reversed_interval_has_no_slots() -> None:
    times = RunTimes.default()

    assert times.slots_between(at(27, 12), at(27, 12)) == ()
    assert times.slots_between(at(27, 18), at(27, 9)) == ()


def test_instants_in_another_time_zone_are_read_in_sao_paulo() -> None:
    # 17:00 UTC is 14:00 in Sao Paulo (UTC-3).
    after, until = datetime(2026, 12, 27, 16, 59, tzinfo=UTC), datetime(2026, 12, 27, 17, 0, tzinfo=UTC)

    assert RunTimes((time(14),)).slots_between(after, until) == (at(27, 14),)
