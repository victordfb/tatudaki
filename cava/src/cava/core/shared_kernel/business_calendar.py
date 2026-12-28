from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import cache

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

FIRST_YEAR_OF_NATIONAL_CONSCIENCIA_NEGRA = 2024  # Lei 14.759/2023
SATURDAY = 5


@dataclass(frozen=True, slots=True, order=True)
class Holiday:
    day: date
    name: str


class BusinessCalendar:
    """Brazilian national business days (decision B2): Monday to Friday, minus the federal national holidays
    and any extra non-business dates (e.g. Carnival or Corpus Christi, which are only pontos facultativos)."""

    def __init__(self, extra_holidays: Iterable[date] = ()) -> None:
        self._extra_holidays = frozenset(extra_holidays)

    @staticmethod
    def national_holidays(year: int) -> tuple[Holiday, ...]:
        return _national_holidays(year)

    def is_business_day(self, day: date) -> bool:
        return (
            day.weekday() < SATURDAY
            and day not in _national_holiday_dates(day.year)
            and day not in self._extra_holidays
        )

    def next_business_day(self, day: date) -> date:
        candidate = day + timedelta(days=1)
        while not self.is_business_day(candidate):
            candidate += timedelta(days=1)
        return candidate

    def add_business_days(self, start: date, business_days: int) -> date:
        # BR-ORD-11 / B2: counting starts at the first business day strictly after the start date,
        # whether or not the start date itself is a business day.
        if business_days < 0:
            raise ValueError(f"business_days must not be negative, got {business_days}")
        day = start
        for _ in range(business_days):
            day = self.next_business_day(day)
        return day

    def business_days_between(self, start: date, end: date) -> int:
        """The inverse of `add_business_days`: the smallest n with `add_business_days(start, n) >= end`, so an end
        that is not a business day counts up to the next business day."""
        if end < start:
            raise ValueError(f"end {end} is before start {start}")
        business_days = 0
        day = start
        while day < end:
            day = self.next_business_day(day)
            business_days += 1
        return business_days

    def to_calendar_date(self, observed_at: datetime, business_days: int) -> date:
        if observed_at.tzinfo is None or observed_at.utcoffset() is None:
            raise ValueError(f"{observed_at.isoformat()} is a naive datetime; a timezone-aware instant is required")
        return self.add_business_days(observed_at.astimezone(BUSINESS_TIME_ZONE).date(), business_days)


@cache
def _national_holidays(year: int) -> tuple[Holiday, ...]:
    holidays = [
        Holiday(date(year, 1, 1), "Confraternização Universal"),
        Holiday(_easter_sunday(year) - timedelta(days=2), "Paixão de Cristo"),
        Holiday(date(year, 4, 21), "Tiradentes"),
        Holiday(date(year, 5, 1), "Dia do Trabalho"),
        Holiday(date(year, 9, 7), "Independência do Brasil"),
        Holiday(date(year, 10, 12), "Nossa Senhora Aparecida"),
        Holiday(date(year, 11, 2), "Finados"),
        Holiday(date(year, 11, 15), "Proclamação da República"),
        Holiday(date(year, 12, 25), "Natal"),
    ]
    if year >= FIRST_YEAR_OF_NATIONAL_CONSCIENCIA_NEGRA:
        holidays.append(Holiday(date(year, 11, 20), "Dia Nacional de Zumbi e da Consciência Negra"))
    return tuple(sorted(holidays))


@cache
def _national_holiday_dates(year: int) -> frozenset[date]:
    return frozenset(holiday.day for holiday in _national_holidays(year))


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian (Meeus/Jones/Butcher) algorithm."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7  # noqa: E741
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)
