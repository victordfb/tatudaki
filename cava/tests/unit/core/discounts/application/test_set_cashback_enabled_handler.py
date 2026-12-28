from datetime import timedelta
from decimal import Decimal

import pytest

from cava.core.discounts.application.commands.add_cashback_rule import AddCashbackRule
from cava.core.discounts.application.commands.set_cashback_enabled import (
    CashbackSwitched,
    SetCashbackEnabled,
    UnknownCashbackProvider,
)
from cava.core.discounts.application.handlers.add_cashback_rule_handler import AddCashbackRuleHandler
from cava.core.discounts.application.handlers.list_cashback_rules_handler import ListCashbackRulesHandler
from cava.core.discounts.application.handlers.set_cashback_enabled_handler import SetCashbackEnabledHandler
from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
from cava.core.discounts.infrastructure.in_memory import FixedKnownSources, InMemoryCashbackRuleRepository
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Err, Ok


@pytest.fixture
def rules() -> InMemoryCashbackRuleRepository:
    return InMemoryCashbackRuleRepository()


@pytest.fixture
def switch(rules: InMemoryCashbackRuleRepository, clock: FakeClock) -> SetCashbackEnabledHandler:
    AddCashbackRuleHandler(rules, FixedKnownSources(["Kabum", "Pichau"]), clock).handle(
        AddCashbackRule("Kabum", "Méliuz", "portal", Decimal("3"))
    )
    AddCashbackRuleHandler(rules, FixedKnownSources(["Kabum", "Pichau"]), clock).handle(
        AddCashbackRule("Pichau", "Méliuz", "portal", Decimal("2"))
    )
    return SetCashbackEnabledHandler(rules, clock)


def test_switching_off_a_provider_reports_the_change_and_logs_it(
    switch: SetCashbackEnabledHandler, rules: InMemoryCashbackRuleRepository, clock: FakeClock
) -> None:
    result = switch.handle(SetCashbackEnabled("méliuz", False))

    assert result == Ok(CashbackSwitched("Méliuz", False, changed=True))
    assert [(entry.provider, entry.enabled, entry.changed_at) for entry in rules.switch_log] == [
        ("Méliuz", False, clock.now())
    ]


def test_a_provider_with_no_switch_row_is_enabled_so_switching_on_changes_nothing(
    switch: SetCashbackEnabledHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    result = switch.handle(SetCashbackEnabled("Méliuz", True))

    assert result == Ok(CashbackSwitched("Méliuz", True, changed=False))
    assert rules.switch_log == []
    assert rules.switch_for("Méliuz") is None


def test_setting_the_current_state_again_writes_nothing(
    switch: SetCashbackEnabledHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    switch.handle(SetCashbackEnabled("Méliuz", False))

    again = switch.handle(SetCashbackEnabled("MÉLIUZ", False))

    assert again == Ok(CashbackSwitched("Méliuz", False, changed=False))
    assert len(rules.switch_log) == 1


def test_every_real_change_is_appended_to_the_log(
    switch: SetCashbackEnabledHandler, rules: InMemoryCashbackRuleRepository, clock: FakeClock
) -> None:
    switch.handle(SetCashbackEnabled("Méliuz", False))
    clock.advance(timedelta(hours=1))
    switch.handle(SetCashbackEnabled("Méliuz", True))
    clock.advance(timedelta(hours=1))
    switch.handle(SetCashbackEnabled("Méliuz", False))

    assert [entry.enabled for entry in rules.switch_log] == [False, True, False]
    assert [entry.changed_at for entry in rules.switch_log] == sorted(entry.changed_at for entry in rules.switch_log)
    assert rules.switch_for("Méliuz") == rules.switch_log[-1]


def test_a_provider_with_no_rule_ever_added_is_refused_and_nothing_is_logged(
    switch: SetCashbackEnabledHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    result = switch.handle(SetCashbackEnabled("Cuponomia", False))

    assert result == Err(UnknownCashbackProvider("Cuponomia"))
    assert "Cuponomia" in result.error.message
    assert rules.switch_log == []


def test_the_rules_and_their_versions_are_not_touched_and_come_back_when_switched_on(
    switch: SetCashbackEnabledHandler, rules: InMemoryCashbackRuleRepository
) -> None:
    before = rules.all_for_listing(include_history=True)

    switch.handle(SetCashbackEnabled("Méliuz", False))
    off = ListCashbackRulesHandler(rules).handle(ListCashbackRules())
    assert rules.all_for_listing(include_history=True) == before
    switch.handle(SetCashbackEnabled("Méliuz", True))
    on = ListCashbackRulesHandler(rules).handle(ListCashbackRules())

    assert isinstance(off, Ok)
    assert isinstance(on, Ok)
    assert [view.provider_enabled for view in off.value] == [False, False]
    assert [view.provider_enabled for view in on.value] == [True, True]
    assert rules.all_for_listing(include_history=True) == before


def test_the_switch_covers_every_source_of_the_provider_only(
    switch: SetCashbackEnabledHandler, rules: InMemoryCashbackRuleRepository, clock: FakeClock
) -> None:
    AddCashbackRuleHandler(rules, FixedKnownSources(["Kabum"]), clock).handle(
        AddCashbackRule("Kabum", "Cuponomia", "portal", Decimal("5"))
    )

    switch.handle(SetCashbackEnabled("Méliuz", False))

    flags = {
        (rule.source, rule.provider): enabled for rule, enabled in rules.current_with_switches({"Kabum", "Pichau"})
    }
    assert flags == {("Kabum", "Méliuz"): False, ("Pichau", "Méliuz"): False, ("Kabum", "Cuponomia"): True}
