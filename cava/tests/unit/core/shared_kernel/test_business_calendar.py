import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from cava.core.shared_kernel.business_calendar import BusinessCalendar, Holiday

SHARED_HOLIDAY_FIXTURE = (
    Path(__file__).resolve().parents[5] / "contracts" / "calendar" / "br-national-holidays-2026-2030.json"
)


def load_shared_holiday_fixture() -> dict[str, Any]:
    fixture: dict[str, Any] = json.loads(SHARED_HOLIDAY_FIXTURE.read_text(encoding="utf-8"))
    return fixture


def test_computed_national_holidays_match_the_shared_fixture() -> None:
    fixture = load_shared_holiday_fixture()
    entries = [(entry["date"], entry["name"]) for entry in fixture["holidays"]]
    years = range(fixture["first_year"], fixture["last_year"] + 1)

    for year in years:
        computed = [(holiday.day.isoformat(), holiday.name) for holiday in BusinessCalendar.national_holidays(year)]
        assert computed == [entry for entry in entries if entry[0].startswith(f"{year}-")]
    assert all(int(entry_date[:4]) in years for entry_date, _ in entries)
    assert [entry_date for entry_date, _ in entries] == sorted(entry_date for entry_date, _ in entries)


@pytest.mark.parametrize(
    "good_friday",
    [date(2026, 4, 3), date(2027, 3, 26), date(2028, 4, 14), date(2029, 3, 30), date(2030, 4, 19)],
)
def test_good_friday_is_computed_from_easter(good_friday: date) -> None:
    assert Holiday(good_friday, "Paixão de Cristo") in BusinessCalendar.national_holidays(good_friday.year)


def test_consciencia_negra_is_a_national_holiday_from_2024() -> None:
    def holiday_dates(year: int) -> set[date]:
        return {holiday.day for holiday in BusinessCalendar.national_holidays(year)}

    assert date(2023, 11, 20) not in holiday_dates(2023)
    assert date(2024, 11, 20) in holiday_dates(2024)


def test_national_holidays_are_sorted_by_date() -> None:
    holidays = BusinessCalendar.national_holidays(2026)

    assert list(holidays) == sorted(holidays)
    assert len(holidays) == 10


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 12, 19), False),  # Saturday
        (date(2026, 12, 20), False),  # Sunday
        (date(2026, 12, 25), False),  # Natal
        (date(2026, 4, 3), False),  # Paixão de Cristo
        (date(2026, 2, 16), True),  # Carnival Monday is only a ponto facultativo
        (date(2026, 12, 21), True),
    ],
)
def test_is_business_day(day: date, expected: bool) -> None:
    assert BusinessCalendar().is_business_day(day) is expected


def test_extra_holidays_are_not_business_days() -> None:
    calendar = BusinessCalendar(extra_holidays=[date(2026, 2, 16)])

    assert not calendar.is_business_day(date(2026, 2, 16))


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2026, 12, 18), date(2026, 12, 21)),
        (date(2026, 12, 24), date(2026, 12, 28)),
        (date(2026, 12, 31), date(2027, 1, 4)),
    ],
)
def test_next_business_day_is_strictly_after_the_given_day(day: date, expected: date) -> None:
    assert BusinessCalendar().next_business_day(day) == expected


@pytest.mark.parametrize(
    ("start", "business_days", "expected"),
    [
        (date(2026, 12, 21), 0, date(2026, 12, 21)),
        (date(2026, 12, 25), 0, date(2026, 12, 25)),
        (date(2026, 12, 19), 1, date(2026, 12, 21)),
        (date(2026, 4, 2), 1, date(2026, 4, 6)),
        (date(2026, 12, 18), 7, date(2026, 12, 30)),
    ],
)
def test_add_business_days_counts_from_the_next_business_day(start: date, business_days: int, expected: date) -> None:
    assert BusinessCalendar().add_business_days(start, business_days) == expected


def test_add_business_days_skips_extra_holidays() -> None:
    calendar = BusinessCalendar(extra_holidays=[date(2026, 12, 28)])

    assert calendar.add_business_days(date(2026, 12, 18), 7) == date(2026, 12, 31)


def test_add_business_days_rejects_negative_counts() -> None:
    with pytest.raises(ValueError, match="negative"):
        BusinessCalendar().add_business_days(date(2026, 12, 18), -1)


def test_to_calendar_date_uses_the_sao_paulo_local_date() -> None:
    # 2026-12-22T01:00Z is Monday 21 Dec 22:00 in São Paulo; a UTC-date count would give Wed 23 Dec.
    observed_at = datetime(2026, 12, 22, 1, 0, tzinfo=UTC)

    assert BusinessCalendar().to_calendar_date(observed_at, 1) == date(2026, 12, 22)


def test_to_calendar_date_rejects_naive_datetimes() -> None:
    with pytest.raises(ValueError, match="naive"):
        BusinessCalendar().to_calendar_date(datetime(2026, 12, 22, 1, 0), 1)


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        (date(2026, 12, 21), date(2026, 12, 21), 0),  # same day
        (date(2026, 12, 18), date(2026, 12, 21), 1),  # Friday to Monday
        (date(2026, 12, 21), date(2026, 12, 22), 1),
        (date(2026, 12, 21), date(2026, 12, 29), 5),  # Natal on the 25th and the weekend are skipped
        (date(2026, 12, 24), date(2026, 12, 28), 1),  # Natal and the weekend in between
        (date(2026, 12, 18), date(2026, 12, 19), 1),  # a Saturday counts up to the next business day
        (date(2026, 12, 18), date(2026, 12, 20), 1),  # a Sunday too
        (date(2026, 12, 19), date(2026, 12, 20), 1),  # starting on a weekend
        (date(2026, 12, 19), date(2026, 12, 19), 0),
    ],
)
def test_business_days_between_counts_the_business_days_after_the_start(start: date, end: date, expected: int) -> None:
    assert BusinessCalendar().business_days_between(start, end) == expected


def test_business_days_between_goes_over_a_holiday_and_an_extra_holiday() -> None:
    calendar = BusinessCalendar(extra_holidays=[date(2026, 12, 22)])

    assert calendar.business_days_between(date(2026, 12, 21), date(2026, 12, 23)) == 1  # 22nd is skipped
    assert calendar.business_days_between(date(2026, 12, 21), date(2026, 12, 24)) == 2  # 22nd skipped: 23rd, 24th


def test_business_days_between_refuses_an_end_before_the_start() -> None:
    with pytest.raises(ValueError, match="before start"):
        BusinessCalendar().business_days_between(date(2026, 12, 22), date(2026, 12, 21))


@pytest.mark.parametrize("start", [date(2026, 12, 18), date(2026, 12, 19), date(2026, 12, 23), date(2027, 1, 1)])
def test_business_days_between_is_the_inverse_of_add_business_days(start: date) -> None:
    calendar = BusinessCalendar()

    for business_days in range(31):
        arrival = calendar.add_business_days(start, business_days)
        assert calendar.business_days_between(start, arrival) == business_days
