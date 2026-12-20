from datetime import date, datetime, timedelta
from typing import Protocol
from zoneinfo import ZoneInfo

# Backed by the tzdata package: Windows has no system IANA time-zone database.
BUSINESS_TIME_ZONE = ZoneInfo("America/Sao_Paulo")


class Clock(Protocol):
    def now(self) -> datetime:
        """Current instant, timezone-aware, in BUSINESS_TIME_ZONE."""
        ...

    def today(self) -> date:
        """Current local date in BUSINESS_TIME_ZONE."""
        ...


class SaoPauloClock:
    def now(self) -> datetime:
        return datetime.now(BUSINESS_TIME_ZONE)

    def today(self) -> date:
        return self.now().date()


class FakeClock:
    def __init__(self, now: datetime) -> None:
        self._now = _in_business_time_zone(now)

    def now(self) -> datetime:
        return self._now

    def today(self) -> date:
        return self._now.date()

    def set(self, now: datetime) -> None:
        self._now = _in_business_time_zone(now)

    def advance(self, delta: timedelta) -> None:
        self._now = (self._now + delta).astimezone(BUSINESS_TIME_ZONE)


def _in_business_time_zone(instant: datetime) -> datetime:
    if instant.tzinfo is None or instant.utcoffset() is None:
        raise ValueError(f"{instant.isoformat()} is a naive datetime; a timezone-aware instant is required")
    return instant.astimezone(BUSINESS_TIME_ZONE)
