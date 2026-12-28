from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.watchlists.domain.alert_thresholds import (
    DEFAULT_THRESHOLDS,
    HISTORY_END_MARGIN,
    AlertThresholds,
)
from cava.core.watchlists.domain.list_reference import ListReference, ReferenceKind
from cava.core.watchlists.domain.watchlist_item import WatchlistItem, is_valid_target
from tests.monitoring_world import sao_paulo

PRODUCT = UUID(int=1)


def test_a_positive_or_missing_target_is_valid() -> None:
    assert is_valid_target(None) is True
    assert is_valid_target(Money.of("0.01")) is True


@pytest.mark.parametrize("target", ["0.00", "-1.00"])
def test_a_zero_or_negative_target_is_not_valid(target: str) -> None:
    assert is_valid_target(Money.of(target)) is False


@pytest.mark.parametrize("target", ["0.00", "-3500.00"])
def test_an_item_with_an_invalid_target_cannot_be_built(target: str) -> None:
    with pytest.raises(ValueError, match="must be positive"):
        WatchlistItem(PRODUCT, Money.of(target), sao_paulo(28, 8))


def test_the_added_instant_is_kept_in_the_business_time_zone() -> None:
    item = WatchlistItem(PRODUCT, None, datetime(2026, 12, 28, 11, 0, tzinfo=UTC))

    assert item.added_at == sao_paulo(28, 8)
    assert item.added_at.tzinfo is BUSINESS_TIME_ZONE


def test_a_naive_added_instant_is_rejected() -> None:
    with pytest.raises(ValueError, match="naive"):
        WatchlistItem(PRODUCT, None, datetime(2026, 12, 28, 8, 0))


def test_with_target_changes_or_clears_only_the_target() -> None:
    item = WatchlistItem(PRODUCT, Money.of("3500.00"), sao_paulo(28, 8))

    assert item.with_target(Money.of("3000.00")) == WatchlistItem(PRODUCT, Money.of("3000.00"), sao_paulo(28, 8))
    assert item.with_target(None) == WatchlistItem(PRODUCT, None, sao_paulo(28, 8))
    assert item.target_price == Money.of("3500.00")


def test_with_target_validates_the_new_target() -> None:
    with pytest.raises(ValueError, match="must be positive"):
        WatchlistItem(PRODUCT, None, sao_paulo(28, 8)).with_target(Money.of("0.00"))


def test_a_reference_keeps_its_instant_in_the_business_time_zone_and_rejects_a_naive_one() -> None:
    reference = ListReference(
        PRODUCT, Money.of("10.00"), ReferenceKind.FIRST_PLAN, datetime(2026, 12, 28, 11, tzinfo=UTC), PRODUCT
    )

    assert reference.set_at == sao_paulo(28, 8)
    with pytest.raises(ValueError, match="naive"):
        ListReference(PRODUCT, Money.of("10.00"), ReferenceKind.ALERTED, datetime(2026, 12, 28, 8), PRODUCT)


def test_the_reference_kinds_are_the_stored_texts() -> None:
    assert [kind.value for kind in ReferenceKind] == ["first_plan", "alerted"]


def test_the_default_thresholds_are_the_business_rules() -> None:
    assert AlertThresholds(Decimal(3), 90, 14) == DEFAULT_THRESHOLDS
    assert DEFAULT_THRESHOLDS.low_window.days == 90
    assert DEFAULT_THRESHOLDS.low_min_history.days == 14


def test_the_history_end_margin_is_one_microsecond() -> None:
    assert HISTORY_END_MARGIN.total_seconds() == 0.000001
