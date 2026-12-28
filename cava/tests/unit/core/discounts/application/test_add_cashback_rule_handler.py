from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.discounts.application.commands.add_cashback_rule import (
    AddCashbackRule,
    InvalidCashbackRule,
    ProviderKindConflict,
    RuleAdded,
    RuleChanged,
    RuleUnchanged,
    UnknownCashbackSource,
)
from cava.core.discounts.application.handlers.add_cashback_rule_handler import AddCashbackRuleHandler
from cava.core.discounts.application.handlers.list_cashback_rules_handler import ListCashbackRulesHandler
from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
from cava.core.discounts.domain.cashback_rule import CashbackOrigin
from cava.core.discounts.infrastructure.in_memory import FixedKnownSources, InMemoryCashbackRuleRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok


@pytest.fixture
def rules() -> InMemoryCashbackRuleRepository:
    return InMemoryCashbackRuleRepository()


@pytest.fixture
def handler(rules: InMemoryCashbackRuleRepository, clock: FakeClock) -> AddCashbackRuleHandler:
    return AddCashbackRuleHandler(rules, FixedKnownSources(["Kabum", "Pichau", "Mercado Livre"]), clock)


def portal(**changes: object) -> AddCashbackRule:
    terms: dict[str, object] = {
        "source": "Kabum",
        "provider": "Méliuz",
        "kind": "portal",
        "percent": Decimal("3"),
        "cap": Money.of("100.00"),
    }
    return AddCashbackRule(**(terms | changes))  # type: ignore[arg-type]


def test_a_new_rule_is_saved_with_the_exact_terms_and_version_one(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository, clock: FakeClock
) -> None:
    result = handler.handle(portal(minimum=Money.of("500.00"), void_with_outside_coupons=True))

    assert result == Ok(RuleAdded(1))
    [rule] = rules.all_for_listing(include_history=True)
    assert (rule.source, rule.provider, rule.kind.value, rule.percent, rule.cap) == (
        "Kabum",
        "Méliuz",
        "portal",
        Decimal("3"),
        Money.of("100.00"),
    )
    assert (rule.minimum, rule.void_with_outside_coupons, rule.origin) == (
        Money.of("500.00"),
        True,
        CashbackOrigin.MANUAL,
    )
    assert (rule.version, rule.created_at, rule.ended_at, rule.valid_until) == (1, clock.now(), None, None)


def test_the_same_terms_again_write_nothing_and_say_unchanged(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    handler.handle(portal())

    result = handler.handle(portal())

    assert result == Ok(RuleUnchanged(1))
    assert len(rules.all_for_listing(include_history=True)) == 1


def test_different_terms_close_the_current_version_and_keep_both(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository, clock: FakeClock
) -> None:
    handler.handle(portal())
    clock.advance(timedelta(days=1))

    result = handler.handle(portal(percent=Decimal("4")))

    assert result == Ok(RuleChanged(2))
    first, second = rules.all_for_listing(include_history=True)
    assert (first.version, first.percent, first.ended_at) == (1, Decimal("3"), clock.now())
    assert (second.version, second.percent, second.ended_at) == (2, Decimal("4"), None)
    assert rules.all_for_listing(include_history=False) == (second,)


def test_a_third_version_follows_the_second_even_after_going_back_to_the_first_terms(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    handler.handle(portal())
    handler.handle(portal(percent=Decimal("4")))

    result = handler.handle(portal())

    assert result == Ok(RuleChanged(3))
    assert [rule.version for rule in rules.all_for_listing(include_history=True)] == [1, 2, 3]
    assert [rule.version for rule in rules.all_for_listing(include_history=False)] == [3]


def test_each_term_alone_makes_a_new_version(handler: AddCashbackRuleHandler) -> None:
    handler.handle(portal(minimum=Money.of("10.00")))

    outcomes = [
        handler.handle(portal(cap=Money.of("50.00"), minimum=Money.of("10.00"))),
        handler.handle(portal(cap=Money.of("50.00"), minimum=None)),
        handler.handle(portal(cap=Money.of("50.00"), minimum=None, valid_until=date(2027, 1, 31))),
        handler.handle(
            portal(cap=Money.of("50.00"), minimum=None, valid_until=date(2027, 1, 31), void_with_outside_coupons=True)
        ),
    ]

    assert outcomes == [Ok(RuleChanged(version)) for version in (2, 3, 4, 5)]


def test_the_last_valid_day_is_kept_as_the_end_of_that_day_in_sao_paulo(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    handler.handle(portal(valid_until=date(2026, 12, 31)))

    [rule] = rules.all_for_listing(include_history=False)
    assert rule.valid_until == datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)


def test_today_is_a_valid_last_day_and_yesterday_is_not(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository, clock: FakeClock
) -> None:
    assert handler.handle(portal(valid_until=clock.today())) == Ok(RuleAdded(1))

    result = handler.handle(portal(source="Pichau", valid_until=clock.today() - timedelta(days=1)))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCashbackRule)
    assert len(rules.all_for_listing(include_history=True)) == 1


@pytest.mark.parametrize("percent", [Decimal(0), Decimal(100), Decimal(-5), Decimal("NaN")])
def test_a_percent_outside_zero_and_one_hundred_is_refused_and_nothing_is_saved(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository, percent: Decimal
) -> None:
    result = handler.handle(portal(percent=percent))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCashbackRule)
    assert result.error.message
    assert rules.all_for_listing(include_history=True) == ()


def test_a_percent_that_is_not_a_decimal_is_refused(handler: AddCashbackRuleHandler) -> None:
    result = handler.handle(portal(percent=3))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCashbackRule)


@pytest.mark.parametrize("field", ["cap", "minimum"])
@pytest.mark.parametrize("amount", ["0.00", "-10.00"])
def test_a_zero_or_negative_cap_or_minimum_is_refused(handler: AddCashbackRuleHandler, field: str, amount: str) -> None:
    result = handler.handle(portal(**{field: Money.of(amount)}))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidCashbackRule)


def test_a_blank_source_or_provider_is_refused(handler: AddCashbackRuleHandler) -> None:
    for command in (portal(source="  "), portal(provider=" ")):
        result = handler.handle(command)
        assert isinstance(result, Err)
        assert isinstance(result.error, InvalidCashbackRule)


def test_an_unknown_source_is_refused(handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository) -> None:
    result = handler.handle(portal(source="Loja X"))

    assert result == Err(UnknownCashbackSource("Loja X"))
    assert "Loja X" in result.error.message
    assert rules.all_for_listing(include_history=True) == ()


def test_the_source_is_matched_case_insensitively_and_stored_with_the_known_spelling(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    handler.handle(portal(source="  kABUM "))

    [rule] = rules.all_for_listing(include_history=False)
    assert rule.source == "Kabum"


def test_a_source_that_differs_by_a_space_is_unknown(handler: AddCashbackRuleHandler) -> None:
    result = handler.handle(portal(source="MercadoLivre"))

    assert result == Err(UnknownCashbackSource("MercadoLivre"))


def test_the_first_spelling_of_a_provider_is_the_canonical_one(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    handler.handle(portal(provider="  Méliuz "))

    again = handler.handle(portal(source="Pichau", provider="MÉLIUZ"))

    assert again == Ok(RuleAdded(1))
    assert {rule.provider for rule in rules.all_for_listing(include_history=True)} == {"Méliuz"}


def test_a_provider_written_in_another_case_continues_the_same_versions(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    handler.handle(portal())

    unchanged = handler.handle(portal(provider=" méliuz "))
    changed = handler.handle(portal(provider="MÉLIUZ", percent=Decimal("5")))

    assert unchanged == Ok(RuleUnchanged(1))
    assert changed == Ok(RuleChanged(2))
    assert len(rules.all_for_listing(include_history=False)) == 1


def test_a_source_program_needs_the_provider_to_be_the_source(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    wrong = handler.handle(portal(kind="source_program"))
    right = handler.handle(portal(kind="source_program", provider="kabum", percent=Decimal("1")))

    assert isinstance(wrong, Err)
    assert isinstance(wrong.error, InvalidCashbackRule)
    assert right == Ok(RuleAdded(1))
    [rule] = rules.all_for_listing(include_history=False)
    assert (rule.provider, rule.kind.value) == ("kabum", "source_program")


def test_a_provider_cannot_change_its_kind(handler: AddCashbackRuleHandler) -> None:
    handler.handle(portal())

    result = handler.handle(portal(source="Pichau", provider="MÉLIUZ", kind="source_program"))
    assert result == Err(ProviderKindConflict("Méliuz", "portal"))

    handler.handle(portal(source="Pichau", provider="Pichau", kind="source_program", percent=Decimal("1")))
    conflict = handler.handle(portal(source="Pichau", provider="PICHAU", kind="portal"))
    assert conflict == Err(ProviderKindConflict("Pichau", "source_program"))
    assert "source_program" in conflict.error.message


def test_a_manual_entry_over_a_portal_version_is_a_new_version_even_with_equal_terms(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    from cava.core.discounts.domain.cashback_rule import CashbackKind, CashbackRule, CashbackRuleId

    rules.apply(
        (),
        (
            CashbackRule(
                CashbackRuleId.new(),
                "Kabum",
                "Méliuz",
                CashbackKind.PORTAL,
                Decimal("3"),
                CashbackOrigin.PORTAL,
                1,
                datetime(2026, 12, 19, tzinfo=BUSINESS_TIME_ZONE),
            ),
        ),
    )

    result = handler.handle(portal(cap=None))

    assert result == Ok(RuleChanged(2))
    assert [rule.origin for rule in rules.all_for_listing(include_history=True)] == [
        CashbackOrigin.PORTAL,
        CashbackOrigin.MANUAL,
    ]


def test_listing_shows_the_exact_terms_and_the_history_on_request(
    handler: AddCashbackRuleHandler, rules: InMemoryCashbackRuleRepository, clock: FakeClock
) -> None:
    handler.handle(portal(valid_until=date(2026, 12, 31)))
    clock.advance(timedelta(days=1))
    handler.handle(portal(percent=Decimal("4"), valid_until=date(2026, 12, 31)))
    listing = ListCashbackRulesHandler(rules)

    current = listing.handle(ListCashbackRules())
    everything = listing.handle(ListCashbackRules(include_history=True))

    assert isinstance(current, Ok)
    assert isinstance(everything, Ok)
    [now_view] = current.value
    assert (now_view.percent, now_view.cap, now_view.valid_until, now_view.ended_at) == (
        Decimal("4"),
        Money.of("100.00"),
        date(2026, 12, 31),
        None,
    )
    old_view, newer_view = everything.value
    assert (old_view.version, old_view.origin, old_view.ended_at) == (1, "manual", clock.now())
    assert old_view.created_at == clock.now() - timedelta(days=1)
    assert newer_view == now_view
