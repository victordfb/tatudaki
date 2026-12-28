from contextlib import contextmanager
from datetime import timedelta
from decimal import Decimal

import pytest

from cava.core.discounts.application.commands.add_cashback_rule import AddCashbackRule
from cava.core.discounts.application.commands.refresh_cashback_rules import (
    CashbackProviderFailed,
    CashbackRefreshSummary,
    RefreshCashbackRules,
    UnknownCashbackPortal,
)
from cava.core.discounts.application.handlers.add_cashback_rule_handler import AddCashbackRuleHandler
from cava.core.discounts.application.handlers.refresh_cashback_rules_handler import RefreshCashbackRulesHandler
from cava.core.discounts.application.ports.cashback_providers import (
    CashbackFetchFailure,
    CashbackFetchFailureKind,
    PortalRate,
)
from cava.core.discounts.domain.cashback_rule import CashbackOrigin
from cava.core.discounts.infrastructure.in_memory import (
    FixedKnownSources,
    InMemoryCashbackProviders,
    InMemoryCashbackRuleRepository,
)
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

SOURCES = FixedKnownSources(["Kabum", "Pichau", "Terabyte", "Mercado Livre"])


class FakePortal:
    def __init__(self, answer: Result[tuple[PortalRate, ...], CashbackFetchFailure]) -> None:
        self.answer = answer
        self.fetches = 0
        self.open_count = 0
        self.closed_count = 0

    def fetch(self) -> Result[tuple[PortalRate, ...], CashbackFetchFailure]:
        self.fetches += 1
        return self.answer


def rates(*entries: tuple[str, str | None]) -> Result[tuple[PortalRate, ...], CashbackFetchFailure]:
    return Ok(
        tuple(PortalRate(name, None if text is None else Decimal(text), text is not None) for name, text in entries)
    )


@pytest.fixture
def rules() -> InMemoryCashbackRuleRepository:
    return InMemoryCashbackRuleRepository()


@pytest.fixture
def portal() -> FakePortal:
    return FakePortal(rates(("Kabum", "3"), ("Pichau", "2.5"), ("Loja Desconhecida", "5"), ("Terabyte", None)))


def refresher(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock, name: str = "Méliuz"
) -> RefreshCashbackRulesHandler:
    class Providers(InMemoryCashbackProviders):
        @contextmanager
        def open(self, name):
            portal.open_count += 1
            try:
                with super().open(name) as provider:
                    yield provider
            finally:
                portal.closed_count += 1

    return RefreshCashbackRulesHandler(rules, Providers({name: portal}), SOURCES, clock)


def current(rules: InMemoryCashbackRuleRepository) -> dict[str, Decimal]:
    return {rule.source: rule.percent for rule in rules.all_for_listing(include_history=False)}


def summary(**counts: int) -> CashbackRefreshSummary:
    zero = {
        "added": 0,
        "changed": 0,
        "unchanged": 0,
        "ended": 0,
        "skipped_manual": 0,
        "ignored_stores": 0,
        "unreadable": 0,
    }
    return CashbackRefreshSummary(**(zero | counts))


def test_the_page_adds_a_portal_rule_for_each_readable_known_store(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(added=2, ignored_stores=1, unreadable=1))
    assert current(rules) == {"Kabum": Decimal("3"), "Pichau": Decimal("2.5")}
    kabum, pichau = rules.all_for_listing(include_history=False)
    assert (kabum.origin, kabum.kind.value, kabum.provider, kabum.version) == (
        CashbackOrigin.PORTAL,
        "portal",
        "Méliuz",
        1,
    )
    assert (kabum.cap, kabum.minimum, kabum.valid_until, kabum.created_at) == (None, None, None, clock.now())
    assert pichau.origin is CashbackOrigin.PORTAL


def test_the_portal_is_opened_once_and_released(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert (portal.open_count, portal.fetches, portal.closed_count) == (1, 1, 1)


def test_the_portal_name_is_found_ignoring_case_and_accents(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("  meliuz "))

    assert isinstance(result, Ok)
    assert {rule.provider for rule in rules.all_for_listing(include_history=False)} == {"Méliuz"}


def test_a_second_refresh_of_the_same_page_changes_nothing(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    handler = refresher(rules, portal, clock)
    handler.handle(RefreshCashbackRules("Méliuz"))
    before = rules.all_for_listing(include_history=True)

    result = handler.handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(unchanged=2, ignored_stores=1, unreadable=1))
    assert rules.all_for_listing(include_history=True) == before


def test_a_new_rate_closes_the_old_version_and_opens_a_new_one(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    handler = refresher(rules, portal, clock)
    handler.handle(RefreshCashbackRules("Méliuz"))
    clock.advance(timedelta(days=1))
    portal.answer = rates(("Kabum", "4"), ("Pichau", "2.5"))

    result = handler.handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(changed=1, unchanged=1))
    history = [(rule.source, rule.version, rule.percent, rule.ended_at) for rule in rules.all_for_listing(True)]
    assert history == [
        ("Kabum", 1, Decimal("3"), clock.now()),
        ("Kabum", 2, Decimal("4"), None),
        ("Pichau", 1, Decimal("2.5"), None),
    ]


def test_a_manual_rule_is_never_replaced_by_a_refresh(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    AddCashbackRuleHandler(rules, SOURCES, clock).handle(
        AddCashbackRule("Kabum", "Méliuz", "portal", Decimal("3"), cap=Money.of("100.00"))
    )
    portal.answer = rates(("Kabum", "9"), ("Pichau", "2.5"))
    before = rules.all_for_listing(include_history=True)

    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(added=1, skipped_manual=1))
    [kabum, _] = rules.all_for_listing(include_history=False)
    assert (kabum.origin, kabum.percent, kabum.cap, kabum.version) == (
        CashbackOrigin.MANUAL,
        Decimal("3"),
        Money.of("100.00"),
        1,
    )
    assert before[0] == kabum


def test_a_manual_rule_is_skipped_even_when_the_page_has_the_same_rate(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    AddCashbackRuleHandler(rules, SOURCES, clock).handle(AddCashbackRule("Kabum", "Méliuz", "portal", Decimal("3")))

    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert isinstance(result, Ok)
    assert result.value.skipped_manual == 1
    assert result.value.unchanged == 0


def test_a_manual_rule_that_the_page_no_longer_lists_is_not_ended(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    AddCashbackRuleHandler(rules, SOURCES, clock).handle(AddCashbackRule("Terabyte", "Méliuz", "portal", Decimal("1")))
    portal.answer = rates(("Kabum", "3"))

    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(added=1))
    assert current(rules) == {"Kabum": Decimal("3"), "Terabyte": Decimal("1")}


def test_a_portal_version_that_the_page_no_longer_lists_is_ended(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    handler = refresher(rules, portal, clock)
    handler.handle(RefreshCashbackRules("Méliuz"))
    clock.advance(timedelta(days=1))
    portal.answer = rates(("Kabum", "3"))

    result = handler.handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(unchanged=1, ended=1))
    assert current(rules) == {"Kabum": Decimal("3")}
    [pichau] = [rule for rule in rules.all_for_listing(include_history=True) if rule.source == "Pichau"]
    assert pichau.ended_at == clock.now()


def test_another_providers_rules_are_untouched_by_a_refresh(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    AddCashbackRuleHandler(rules, SOURCES, clock).handle(AddCashbackRule("Pichau", "Cuponomia", "portal", Decimal("5")))
    handler = refresher(rules, portal, clock)
    handler.handle(RefreshCashbackRules("Méliuz"))
    portal.answer = rates(("Kabum", "3"))
    handler.handle(RefreshCashbackRules("Méliuz"))

    cuponomia = [rule for rule in rules.all_for_listing(include_history=True) if rule.provider == "Cuponomia"]

    assert [(rule.percent, rule.ended_at) for rule in cuponomia] == [(Decimal("5"), None)]


def test_a_store_listed_twice_is_unreadable_and_none_of_its_entries_is_stored(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    portal.answer = rates(("Kabum", "3"), ("kabum", "4"), ("Pichau", "2"))

    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(added=1, unreadable=1))
    assert current(rules) == {"Pichau": Decimal("2")}


def test_a_store_listed_twice_does_not_end_an_existing_portal_version_by_looking_missing(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    handler = refresher(rules, portal, clock)
    handler.handle(RefreshCashbackRules("Méliuz"))
    portal.answer = rates(("Kabum", "3"), ("Kabum", "4"), ("Pichau", "2.5"))

    result = handler.handle(RefreshCashbackRules("Méliuz"))

    assert isinstance(result, Ok)
    assert result.value.ended == 0
    assert current(rules)["Kabum"] == Decimal("3")


def test_store_names_match_ignoring_accents_and_case_but_not_spaces(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    portal.answer = rates((" KABUM ", "3"), ("MercadoLivre", "2"), ("mercado livre", "1"))

    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(added=2, ignored_stores=1))
    assert current(rules) == {"Kabum": Decimal("3"), "Mercado Livre": Decimal("1")}


@pytest.mark.parametrize("percent", ["0", "100", "250"])
def test_a_rate_the_domain_refuses_is_unreadable_and_never_raises(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock, percent: str
) -> None:
    portal.answer = rates(("Kabum", percent), ("Pichau", "2"))

    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Méliuz"))

    assert result == Ok(summary(added=1, unreadable=1))


def test_an_unknown_portal_is_reported_and_nothing_is_opened(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    result = refresher(rules, portal, clock).handle(RefreshCashbackRules("Cuponomia"))

    assert result == Err(UnknownCashbackPortal("Cuponomia"))
    assert "Cuponomia" in result.error.message
    assert portal.open_count == 0


@pytest.mark.parametrize("kind", list(CashbackFetchFailureKind))
def test_a_failed_read_returns_the_failure_and_changes_nothing(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock, kind: CashbackFetchFailureKind
) -> None:
    handler = refresher(rules, portal, clock)
    handler.handle(RefreshCashbackRules("Méliuz"))
    before = rules.all_for_listing(include_history=True)
    portal.answer = Err(CashbackFetchFailure(kind, "https://portal.example/lojas answered HTTP 503"))

    result = handler.handle(RefreshCashbackRules("Méliuz"))

    assert result == Err(CashbackProviderFailed(kind.value, "https://portal.example/lojas answered HTTP 503"))
    assert rules.all_for_listing(include_history=True) == before


def test_an_empty_store_list_is_a_failure_that_ends_nothing(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    handler = refresher(rules, portal, clock)
    handler.handle(RefreshCashbackRules("Méliuz"))
    before = rules.all_for_listing(include_history=True)
    portal.answer = Ok(())

    result = handler.handle(RefreshCashbackRules("Méliuz"))

    assert isinstance(result, Err)
    assert isinstance(result.error, CashbackProviderFailed)
    assert result.error.kind == "unreadable"
    assert rules.all_for_listing(include_history=True) == before


def test_the_failure_detail_is_one_short_line() -> None:
    failure = CashbackProviderFailed("unreadable", "line one\n   line two " + "x" * 2000)

    assert "\n" not in failure.detail
    assert len(failure.detail) <= 500
    assert failure.detail.startswith("line one line two")


def test_the_port_failure_detail_is_also_one_short_line() -> None:
    failure = CashbackFetchFailure(CashbackFetchFailureKind.UNEXPECTED, "a\nb  c " + "y" * 900)

    assert failure.detail.startswith("a b c y")
    assert len(failure.detail) <= 500


def test_a_portal_whose_name_already_has_source_program_rules_fails_safe(
    rules: InMemoryCashbackRuleRepository, portal: FakePortal, clock: FakeClock
) -> None:
    AddCashbackRuleHandler(rules, SOURCES, clock).handle(
        AddCashbackRule("Kabum", "Kabum", "source_program", Decimal("1"))
    )
    handler = RefreshCashbackRulesHandler(rules, InMemoryCashbackProviders({"Kabum": portal}), SOURCES, clock)

    result = handler.handle(RefreshCashbackRules("Kabum"))

    assert isinstance(result, Err)
    assert isinstance(result.error, CashbackProviderFailed)
    assert len(rules.all_for_listing(include_history=True)) == 1


def test_portal_rate_is_readable_only_with_a_percent_and_ok_text() -> None:
    assert PortalRate("Kabum", Decimal("3")).is_readable
    assert not PortalRate("Kabum", None, text_ok=False).is_readable
    assert not PortalRate("Kabum", Decimal("3"), text_ok=False).is_readable
    assert not PortalRate("Kabum", None).is_readable
