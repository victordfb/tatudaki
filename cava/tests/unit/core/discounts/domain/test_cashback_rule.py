from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from cava.core.discounts.domain.cashback_provider import CashbackProviderSwitch
from cava.core.discounts.domain.cashback_rule import (
    CashbackKind,
    CashbackOrigin,
    CashbackRule,
    CashbackRuleId,
    InvalidCashbackRuleError,
    canonical_provider,
    end_of_day,
    provider_key,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def a_rule(**changes: object) -> CashbackRule:
    terms: dict[str, object] = {
        "rule_id": CashbackRuleId.new(),
        "source": "Kabum",
        "provider": "Méliuz",
        "kind": CashbackKind.PORTAL,
        "percent": Decimal("3"),
        "origin": CashbackOrigin.MANUAL,
        "version": 1,
        "created_at": NOW,
        "cap": Money.of("100.00"),
    }
    return CashbackRule(**(terms | changes))  # type: ignore[arg-type]


def test_a_rule_keeps_the_exact_terms_it_was_given() -> None:
    rule = a_rule(minimum=Money.of("500.00"), void_with_outside_coupons=True)

    assert (rule.source, rule.provider, rule.percent, rule.cap, rule.minimum) == (
        "Kabum",
        "Méliuz",
        Decimal("3"),
        Money.of("100.00"),
        Money.of("500.00"),
    )
    assert rule.void_with_outside_coupons is True
    assert rule.is_current is True


@pytest.mark.parametrize("percent", [Decimal(0), Decimal(100), Decimal(-1), Decimal("100.01"), Decimal("NaN")])
def test_a_percent_outside_zero_and_one_hundred_is_refused(percent: Decimal) -> None:
    with pytest.raises(InvalidCashbackRuleError):
        a_rule(percent=percent)


@pytest.mark.parametrize("percent", [3, 3.5, "3"])
def test_a_percent_that_is_not_a_decimal_is_refused(percent: object) -> None:
    with pytest.raises(InvalidCashbackRuleError):
        a_rule(percent=percent)


@pytest.mark.parametrize("percent", [Decimal("0.01"), Decimal("99.99")])
def test_the_edges_inside_the_range_are_accepted(percent: Decimal) -> None:
    assert a_rule(percent=percent).percent == percent


@pytest.mark.parametrize("field", ["cap", "minimum"])
@pytest.mark.parametrize("amount", ["0.00", "-1.00"])
def test_a_zero_or_negative_cap_or_minimum_is_refused(field: str, amount: str) -> None:
    with pytest.raises(InvalidCashbackRuleError):
        a_rule(**{field: Money.of(amount)})


@pytest.mark.parametrize("field", ["source", "provider"])
@pytest.mark.parametrize("blank", ["", "   "])
def test_a_blank_source_or_provider_is_refused(field: str, blank: str) -> None:
    with pytest.raises(InvalidCashbackRuleError):
        a_rule(**{field: blank})


def test_a_version_below_one_is_refused() -> None:
    with pytest.raises(InvalidCashbackRuleError):
        a_rule(version=0)


@pytest.mark.parametrize("field", ["created_at", "valid_until"])
def test_a_naive_instant_is_refused(field: str) -> None:
    with pytest.raises(InvalidCashbackRuleError):
        a_rule(**{field: datetime(2026, 12, 20, 10, 0)})


def test_a_source_program_needs_its_provider_to_be_the_source() -> None:
    assert a_rule(kind=CashbackKind.SOURCE_PROGRAM, provider="  kabum ").kind is CashbackKind.SOURCE_PROGRAM
    with pytest.raises(InvalidCashbackRuleError):
        a_rule(kind=CashbackKind.SOURCE_PROGRAM, provider="Méliuz")


def test_the_last_valid_day_lasts_until_the_end_of_that_day_in_sao_paulo() -> None:
    end = end_of_day(date(2026, 12, 31))

    assert end.tzinfo is BUSINESS_TIME_ZONE
    assert (end.year, end.month, end.day, end.hour, end.minute, end.second) == (2026, 12, 31, 23, 59, 59)
    assert end > datetime(2026, 12, 31, 23, 59, tzinfo=BUSINESS_TIME_ZONE)
    assert end < datetime(2027, 1, 1, 0, 0, tzinfo=BUSINESS_TIME_ZONE)


def test_providers_are_compared_trimmed_and_case_insensitive() -> None:
    assert provider_key("  MÉLIUZ ") == provider_key("méliuz")
    assert provider_key("Méliuz") != provider_key("Cuponomia")
    assert canonical_provider("  Méliuz  ") == "Méliuz"
    assert a_rule(provider="MÉLIUZ").provider_key == provider_key("Méliuz")


def test_equal_terms_are_equal_whatever_the_identity_version_or_origin() -> None:
    first = a_rule()
    again = a_rule(version=2, origin=CashbackOrigin.PORTAL, created_at=NOW.replace(year=2027), provider=" MÉLIUZ ")

    assert first.terms_equal(again)


@pytest.mark.parametrize(
    "changes",
    [
        {"percent": Decimal("4")},
        {"cap": Money.of("101.00")},
        {"cap": None},
        {"minimum": Money.of("10.00")},
        {"valid_until": datetime(2027, 1, 1, tzinfo=BUSINESS_TIME_ZONE)},
        {"void_with_outside_coupons": True},
        {"source": "Pichau"},
        {"provider": "Cuponomia"},
        {"kind": CashbackKind.SOURCE_PROGRAM, "provider": "Kabum"},
    ],
)
def test_a_different_term_makes_the_rules_differ(changes: dict[str, object]) -> None:
    assert not a_rule().terms_equal(a_rule(**changes))


def test_ending_a_rule_sets_ended_at_and_leaves_the_rest_alone() -> None:
    rule = a_rule()
    later = datetime(2026, 12, 21, tzinfo=BUSINESS_TIME_ZONE)

    ended = rule.ended(later)

    assert ended.ended_at == later
    assert ended.is_current is False
    assert replace(ended, ended_at=None) == rule
    assert rule.ended_at is None


def test_a_switch_needs_a_provider_and_an_aware_instant() -> None:
    switch = CashbackProviderSwitch("  Méliuz ", False, NOW)

    assert (switch.provider_key, switch.canonical_provider) == (provider_key("Méliuz"), "Méliuz")
    with pytest.raises(ValueError, match="provider"):
        CashbackProviderSwitch(" ", True, NOW)
    with pytest.raises(ValueError, match="naive"):
        CashbackProviderSwitch("Méliuz", True, datetime(2026, 12, 20, 10, 0))
