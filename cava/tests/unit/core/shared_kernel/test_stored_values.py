from datetime import UTC, date, datetime

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    money_to_text,
    optional_date_to_text,
    optional_instant_to_text,
    optional_money_to_text,
    text_to_instant,
    text_to_money,
    text_to_optional_date,
    text_to_optional_instant,
    text_to_optional_money,
)


def test_money_is_stored_as_decimal_text() -> None:
    assert money_to_text(Money.of("1099.90")) == "1099.90"
    assert text_to_money("1099.90") == Money.of("1099.90")
    assert optional_money_to_text(Money.of("0.10")) == "0.10"
    assert text_to_optional_money("0.10") == Money.of("0.10")


def test_instants_are_stored_in_utc_and_read_in_sao_paulo() -> None:
    instant = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)

    assert instant_to_text(instant) == "2026-12-27T11:00:00+00:00"
    assert optional_instant_to_text(instant) == "2026-12-27T11:00:00+00:00"
    loaded = text_to_instant("2026-12-27T11:00:00+00:00")
    assert loaded == datetime(2026, 12, 27, 11, 0, tzinfo=UTC)
    assert loaded.tzinfo is BUSINESS_TIME_ZONE
    assert text_to_optional_instant("2026-12-27T11:00:00+00:00") == instant


def test_dates_are_stored_as_iso_text() -> None:
    assert optional_date_to_text(date(2026, 12, 27)) == "2026-12-27"
    assert text_to_optional_date("2026-12-27") == date(2026, 12, 27)


def test_missing_values_stay_missing() -> None:
    assert optional_money_to_text(None) is None
    assert text_to_optional_money(None) is None
    assert optional_instant_to_text(None) is None
    assert text_to_optional_instant(None) is None
    assert optional_date_to_text(None) is None
    assert text_to_optional_date(None) is None
