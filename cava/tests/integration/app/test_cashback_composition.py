from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import (
    build_cashback_providers,
    build_discounts_cashback_catalog,
    build_mediator,
)
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.discounts.application.commands.add_cashback_rule import (
    AddCashbackRule,
    RuleAdded,
    RuleChanged,
    RuleUnchanged,
    UnknownCashbackSource,
)
from cava.core.discounts.application.commands.refresh_cashback_rules import (
    CashbackRefreshSummary,
    RefreshCashbackRules,
    UnknownCashbackPortal,
)
from cava.core.discounts.application.commands.set_cashback_enabled import (
    CashbackSwitched,
    SetCashbackEnabled,
    UnknownCashbackProvider,
)
from cava.core.discounts.application.ports.cashback_providers import PortalRate
from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
from cava.core.discounts.infrastructure.in_memory import InMemoryCashbackProviders
from cava.core.discounts.infrastructure.providers.playwright_cashback_providers import PlaywrightCashbackProviders
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM, PICHAU = Source(SourceId("kabum"), "Kabum"), Source(SourceId("pichau"), "Pichau")


class OnePage:
    def fetch(self):
        return Ok(
            (
                PortalRate("Kabum", Decimal("3")),
                PortalRate("Pichau", Decimal("2.5")),
                PortalRate("Elsewhere", Decimal(1)),
            )
        )


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


def mediator_of(engine: Engine, clock: FakeClock, providers: InMemoryCashbackProviders | None = None) -> Mediator:
    return build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), (), (), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({KABUM: FakeSourceConnector(), PICHAU: FakeSourceConnector()}),
        cashback_providers=providers,
    )


def test_the_four_requests_run_through_the_mediator_over_sqlite(engine: Engine, clock: FakeClock) -> None:
    mediator = mediator_of(engine, clock)

    added = mediator.send(AddCashbackRule("kabum", "Méliuz", "portal", Decimal("3"), cap=Money.of("100.00")))
    again = mediator.send(AddCashbackRule("Kabum", " MÉLIUZ", "portal", Decimal("3"), cap=Money.of("100.00")))
    clock.advance(timedelta(days=1))
    changed = mediator.send(AddCashbackRule("Kabum", "Méliuz", "portal", Decimal("4"), cap=Money.of("100.00")))
    switched = mediator.send(SetCashbackEnabled("méliuz", False))
    listed = mediator.send(ListCashbackRules(include_history=True))

    assert (added, again, changed) == (Ok(RuleAdded(1)), Ok(RuleUnchanged(1)), Ok(RuleChanged(2)))
    assert switched == Ok(CashbackSwitched("Méliuz", False, changed=True))
    assert isinstance(listed, Ok)
    assert [(v.source, v.provider, v.version, v.percent, v.provider_enabled) for v in listed.value] == [
        ("Kabum", "Méliuz", 1, Decimal("3"), False),
        ("Kabum", "Méliuz", 2, Decimal("4"), False),
    ]
    assert listed.value[0].ended_at == NOW + timedelta(days=1)
    assert listed.value[1].ended_at is None


def test_the_errors_come_back_as_results_and_nothing_is_written(engine: Engine, clock: FakeClock) -> None:
    mediator = mediator_of(engine, clock)

    assert mediator.send(AddCashbackRule("Nowhere", "Méliuz", "portal", Decimal(3))) == Err(
        UnknownCashbackSource("Nowhere")
    )
    assert mediator.send(SetCashbackEnabled("Méliuz", False)) == Err(UnknownCashbackProvider("Méliuz"))
    assert mediator.send(RefreshCashbackRules("Méliuz")) == Err(UnknownCashbackPortal("Méliuz"))
    assert mediator.send(ListCashbackRules(include_history=True)) == Ok(())


def test_the_sources_known_to_the_connectors_are_the_known_sources(engine: Engine, clock: FakeClock) -> None:
    mediator = mediator_of(engine, clock)

    assert mediator.send(AddCashbackRule("Pichau", "Méliuz", "portal", Decimal(2))) == Ok(RuleAdded(1))
    assert isinstance(mediator.send(AddCashbackRule("Terabyte", "Méliuz", "portal", Decimal(2))), Err)


def test_a_past_last_valid_day_is_refused_through_the_mediator(engine: Engine, clock: FakeClock) -> None:
    mediator = mediator_of(engine, clock)

    result = mediator.send(AddCashbackRule("Kabum", "Méliuz", "portal", Decimal(3), valid_until=date(2026, 12, 19)))

    assert isinstance(result, Err)


def test_a_refresh_runs_through_the_registered_providers_and_the_catalog_reads_it(
    engine: Engine, clock: FakeClock
) -> None:
    mediator = mediator_of(engine, clock, InMemoryCashbackProviders({"Méliuz": OnePage()}))

    result = mediator.send(RefreshCashbackRules("Méliuz"))

    assert result == Ok(
        CashbackRefreshSummary(
            added=2, changed=0, unchanged=0, ended=0, skipped_manual=0, ignored_stores=1, unreadable=0
        )
    )
    rules = build_discounts_cashback_catalog(engine).cashback_rules_for(frozenset({"Kabum", "Pichau"}))
    assert sorted((rule.source, rule.provider, rule.percent) for rule in rules) == [
        ("Kabum", "Méliuz", Decimal("3")),
        ("Pichau", "Méliuz", Decimal("2.5")),
    ]


def test_without_providers_every_portal_is_unknown(engine: Engine, clock: FakeClock) -> None:
    assert mediator_of(engine, clock, None).send(RefreshCashbackRules("Méliuz")) == Err(UnknownCashbackPortal("Méliuz"))


def test_the_app_providers_offer_meliuz(tmp_path: Path, clock: FakeClock) -> None:
    providers = build_cashback_providers(BrowserSettings(tmp_path), clock)

    assert isinstance(providers, PlaywrightCashbackProviders)
    assert providers.names() == ("Méliuz",)


def test_the_database_catalog_sees_a_switch_made_after_it_was_built(engine: Engine, clock: FakeClock) -> None:
    mediator = mediator_of(engine, clock)
    catalog = build_discounts_cashback_catalog(engine)
    mediator.send(AddCashbackRule("Kabum", "Méliuz", "portal", Decimal(3)))
    assert [rule.provider_enabled for rule in catalog.cashback_rules_for(frozenset({"Kabum"}))] == [True]

    mediator.send(SetCashbackEnabled("Méliuz", False))

    assert [rule.provider_enabled for rule in catalog.cashback_rules_for(frozenset({"Kabum"}))] == [False]
