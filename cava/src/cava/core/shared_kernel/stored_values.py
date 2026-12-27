from datetime import UTC, date, datetime

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

# SQLite has no decimal type and SQLAlchemy's Numeric goes through float there, so Money is stored as text.


def money_to_text(money: Money) -> str:
    return str(money.amount)


def text_to_money(text: str) -> Money:
    return Money.of(text)


def optional_money_to_text(money: Money | None) -> str | None:
    return None if money is None else money_to_text(money)


def text_to_optional_money(text: str | None) -> Money | None:
    return None if text is None else text_to_money(text)


def instant_to_text(instant: datetime) -> str:
    return instant.astimezone(UTC).isoformat()


def text_to_instant(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(BUSINESS_TIME_ZONE)


def optional_instant_to_text(instant: datetime | None) -> str | None:
    return None if instant is None else instant_to_text(instant)


def text_to_optional_instant(text: str | None) -> datetime | None:
    return None if text is None else text_to_instant(text)


def optional_date_to_text(day: date | None) -> str | None:
    return None if day is None else day.isoformat()


def text_to_optional_date(text: str | None) -> date | None:
    return None if text is None else date.fromisoformat(text)
