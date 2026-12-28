from datetime import datetime
from decimal import Decimal

import pytest

from cava.core.discounts.domain.cashback_provider import CashbackProviderSwitch
from cava.core.discounts.domain.cashback_rule import CashbackKind as StoredKind
from cava.core.discounts.domain.cashback_rule import CashbackOrigin, CashbackRuleId
from cava.core.discounts.domain.cashback_rule import CashbackRule as StoredRule
from cava.core.discounts.infrastructure.in_memory import InMemoryCashbackRuleRepository
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.infrastructure.discounts_cashback_catalog import DiscountsCashbackCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
LAST_DAY = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def repository() -> InMemoryCashbackRuleRepository:
    return InMemoryCashbackRuleRepository()


def stored(source: str = "Kabum", provider: str = "Méliuz", version: int = 1, **changes: object) -> StoredRule:
    terms: dict[str, object] = {
        "rule_id": CashbackRuleId.new(),
        "source": source,
        "provider": provider,
        "kind": StoredKind.PORTAL,
        "percent": Decimal("3"),
        "origin": CashbackOrigin.MANUAL,
        "version": version,
        "created_at": NOW,
    }
    return StoredRule(**(terms | changes))  # type: ignore[arg-type]


def test_every_term_of_a_stored_rule_reaches_the_planning_rule(repository: InMemoryCashbackRuleRepository) -> None:
    repository.apply(
        (),
        (
            stored(
                percent=Decimal("2.5"),
                cap=Money.of("100.00"),
                minimum=Money.of("500.00"),
                valid_until=LAST_DAY,
                void_with_outside_coupons=True,
            ),
        ),
    )

    rules = DiscountsCashbackCatalog(repository).cashback_rules_for(frozenset({"Kabum"}))

    assert rules == (
        CashbackRule(
            source="Kabum",
            provider="Méliuz",
            kind=CashbackKind.PORTAL,
            percent=Decimal("2.5"),
            cap=Money.of("100.00"),
            minimum=Money.of("500.00"),
            valid_until=LAST_DAY,
            void_with_outside_coupons=True,
            provider_enabled=True,
        ),
    )
    assert type(rules[0].percent) is Decimal


def test_the_kind_of_a_source_program_is_mapped(repository: InMemoryCashbackRuleRepository) -> None:
    repository.apply((), (stored(provider="Kabum", kind=StoredKind.SOURCE_PROGRAM, percent=Decimal(1)),))

    [rule] = DiscountsCashbackCatalog(repository).cashback_rules_for(frozenset({"Kabum"}))

    assert rule.kind is CashbackKind.SOURCE_PROGRAM


def test_only_the_current_versions_of_the_asked_sources_are_returned(
    repository: InMemoryCashbackRuleRepository,
) -> None:
    old = stored()
    repository.apply((), (old, stored("Pichau"), stored("Terabyte")))
    repository.apply(((old.rule_id, NOW),), (stored(version=2, percent=Decimal(4)),))

    rules = DiscountsCashbackCatalog(repository).cashback_rules_for(frozenset({"Kabum", "Pichau"}))

    assert sorted((rule.source, rule.percent) for rule in rules) == [("Kabum", Decimal(4)), ("Pichau", Decimal(3))]


def test_a_switched_off_provider_is_still_returned_but_disabled(repository: InMemoryCashbackRuleRepository) -> None:
    repository.apply((), (stored(), stored(provider="Cuponomia", percent=Decimal(5))))
    repository.record_switch(CashbackProviderSwitch("Méliuz", False, NOW))

    rules = DiscountsCashbackCatalog(repository).cashback_rules_for(frozenset({"Kabum"}))

    assert {rule.provider: rule.provider_enabled for rule in rules} == {"Méliuz": False, "Cuponomia": True}


def test_an_expired_rule_is_still_mapped_and_left_to_planning(repository: InMemoryCashbackRuleRepository) -> None:
    expired = datetime(2026, 1, 1, tzinfo=BUSINESS_TIME_ZONE)
    repository.apply((), (stored(valid_until=expired),))

    [rule] = DiscountsCashbackCatalog(repository).cashback_rules_for(frozenset({"Kabum"}))

    assert rule.valid_until == expired


def test_no_source_and_no_rule_give_nothing(repository: InMemoryCashbackRuleRepository) -> None:
    catalog = DiscountsCashbackCatalog(repository)

    assert catalog.cashback_rules_for(frozenset()) == ()
    assert catalog.cashback_rules_for(frozenset({"Kabum"})) == ()
