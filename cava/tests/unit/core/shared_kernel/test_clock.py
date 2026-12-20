from datetime import UTC, date, datetime, timedelta

import pytest

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, Clock, FakeClock, SaoPauloClock


def test_sao_paulo_clock_returns_the_current_aware_instant_in_the_business_time_zone() -> None:
    now = SaoPauloClock().now()

    assert now.tzinfo == BUSINESS_TIME_ZONE
    assert abs(now - datetime.now(UTC)) < timedelta(seconds=5)


def test_sao_paulo_clock_today_is_the_local_date_of_now() -> None:
    clock = SaoPauloClock()

    assert clock.today() == clock.now().date()


def test_fake_clock_converts_the_instant_to_sao_paulo() -> None:
    clock = FakeClock(datetime(2026, 12, 19, 2, 30, tzinfo=UTC))

    assert clock.now() == datetime(2026, 12, 18, 23, 30, tzinfo=BUSINESS_TIME_ZONE)
    assert clock.now().tzinfo == BUSINESS_TIME_ZONE
    assert clock.now().utcoffset() == timedelta(hours=-3)
    assert clock.today() == date(2026, 12, 18)


def test_fake_clock_advances() -> None:
    clock = FakeClock(datetime(2026, 12, 18, 23, 30, tzinfo=BUSINESS_TIME_ZONE))

    clock.advance(timedelta(hours=1))

    assert clock.now() == datetime(2026, 12, 19, 0, 30, tzinfo=BUSINESS_TIME_ZONE)
    assert clock.today() == date(2026, 12, 19)


def test_fake_clock_can_be_set() -> None:
    clock = FakeClock(datetime(2026, 12, 18, 12, 0, tzinfo=BUSINESS_TIME_ZONE))

    clock.set(datetime(2027, 1, 4, 12, 0, tzinfo=UTC))

    assert clock.now() == datetime(2027, 1, 4, 9, 0, tzinfo=BUSINESS_TIME_ZONE)


def test_fake_clock_rejects_naive_datetimes() -> None:
    with pytest.raises(ValueError, match="naive"):
        FakeClock(datetime(2026, 12, 18, 12, 0))

    clock = FakeClock(datetime(2026, 12, 18, 12, 0, tzinfo=UTC))
    with pytest.raises(ValueError, match="naive"):
        clock.set(datetime(2026, 12, 18, 12, 0))


def test_both_clocks_satisfy_the_clock_port() -> None:
    clocks: list[Clock] = [SaoPauloClock(), FakeClock(datetime(2026, 12, 18, 12, 0, tzinfo=UTC))]

    assert all(clock.now().tzinfo == BUSINESS_TIME_ZONE for clock in clocks)
