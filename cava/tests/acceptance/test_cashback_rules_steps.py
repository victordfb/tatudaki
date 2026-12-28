import itertools
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine, text

from cava.app.composition_root import build_discounts_cashback_catalog, build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import FakeSourceConnector, InMemorySourceConnectors
from cava.core.discounts.application.commands.add_cashback_rule import (
    AddCashbackRule,
    InvalidCashbackRule,
    UnknownCashbackSource,
)
from cava.core.discounts.application.commands.refresh_cashback_rules import (
    CashbackProviderFailed,
    CashbackRefreshSummary,
    RefreshCashbackRules,
    UnknownCashbackPortal,
)
from cava.core.discounts.application.commands.set_cashback_enabled import SetCashbackEnabled
from cava.core.discounts.application.queries.list_cashback_rules import CashbackRuleView, ListCashbackRules
from cava.core.discounts.infrastructure.in_memory import InMemoryCashbackProviders
from cava.core.discounts.infrastructure.providers.meliuz.meliuz_cashback_provider import (
    STORES_URL,
    MeliuzCashbackProvider,
)
from cava.core.planning.application.commands.create_buy_plan import BuyPlanCreated
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.infrastructure.fixture.planning_fixture import PlanningFixture, parse_planning_fixture
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator, Request
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import SavedPages, changed

scenarios("cashback_rules.feature")

AMOUNT = r"[\d,.]+"
DAY = r"\d{2}/\d{2}/\d{4}"
MOMENT = r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}"
PAGE = (Path(__file__).parent.parent / "fixtures" / "meliuz" / "meliuz_stores.html").read_text(encoding="utf-8")
RATE_OF_KABUM = '<span class="store-name">Kabum</span> <span class="store-rate">3%</span>'


@dataclass
class World:
    engine: Engine
    clock: FakeClock
    sources: tuple[Source, ...] = ()
    pages: SavedPages = field(default_factory=SavedPages)
    orders: list[tuple[str, str, str | None]] = field(default_factory=list)
    plans: list[tuple[BuyPlanCreated, BuyPlanView]] = field(default_factory=list)
    last: Result[object, object] | None = None

    def mediator(self) -> Mediator:
        providers = InMemoryCashbackProviders({"Méliuz": MeliuzCashbackProvider(self.pages)})
        return build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=self._fixture().offer_catalog,
            coupon_catalog=self._fixture().coupon_catalog,
            cashback_catalog=build_discounts_cashback_catalog(self.engine),
            source_connectors=InMemorySourceConnectors({source: FakeSourceConnector() for source in self.sources}),
            cashback_providers=providers,
        )

    def send(self, request: Request[Any, Any]) -> Result[object, object]:
        self.last = self.mediator().send(request)
        return self.last

    def listing(self, include_history: bool) -> tuple[CashbackRuleView, ...]:
        return _value_of(self.mediator().send(ListCashbackRules(include_history)))

    def plan(self) -> tuple[BuyPlanCreated, BuyPlanView]:
        fixture = self._fixture()
        mediator = self.mediator()
        created = _value_of(mediator.send(fixture.create_buy_plan))
        made = created, _value_of(mediator.send(GetPlan(created.buy_plan_id)))
        self.plans.append(made)
        return made

    def _fixture(self) -> PlanningFixture:
        seen_at = (self.clock.now() - timedelta(minutes=10)).isoformat()
        lines = [
            {"label": f"Pedido {source}", "quantity": 1, "accepted_products": [f"pedido-{source.lower()}"]}
            for source, _, _ in self.orders
        ]
        offers = [
            {
                "id": f"{source.lower()}-pedido",
                "product": f"pedido-{source.lower()}",
                "source": source,
                "unit_prices": {"pix": amount},
                "stock": None,
                "per_customer_limit": None,
                "seen_at": seen_at,
                "expected_arrival": None,
            }
            for source, amount, _ in self.orders
        ]
        coupons = [
            {"code": f"CUPOM{index}", "source": source, "discount": {"amount": coupon}, "verification": "verified"}
            for index, (source, _, coupon) in enumerate(self.orders)
            if coupon is not None
        ]
        document = {
            "shopping_list": {"name": "Lista de aceitação", "lines": lines},
            "order_groups": [{"source": source, "shipping_fee": "0.00"} for source, _, _ in self.orders],
            "offers": offers,
            "coupons": coupons,
        }
        return _value_of(parse_planning_fixture(json.dumps(document)))


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    world = World(engine, FakeClock(datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)))
    world.pages.serve(STORES_URL, PAGE)
    yield world
    engine.dispose()


@given(parsers.parse("the known sources {names}"))
def known_sources(world: World, names: str) -> None:
    listed = [name.strip() for name in names.replace(" and ", ", ").split(",")]
    world.sources = tuple(Source(SourceId(name.lower()), name) for name in listed)


@given(parsers.re(rf"the clock is (?P<moment>{MOMENT})"))
@when(parsers.re(rf"the clock is (?P<moment>{MOMENT})"))
def the_clock_is(world: World, moment: str) -> None:
    world.clock.set(_moment(moment))


@given(
    parsers.re(
        rf"a (?P<source>\w+) order of R\$ (?P<amount>{AMOUNT}) PIX(?: with a coupon of R\$ (?P<coupon>{AMOUNT}))?"
        r" and free shipping"
    )
)
@given(parsers.re(rf"a (?P<source>\w+) order of R\$ (?P<amount>{AMOUNT}) PIX with free shipping"))
def an_order(world: World, source: str, amount: str, coupon: str | None = None) -> None:
    world.orders.append((source, _text_of(amount), None if coupon is None else _text_of(coupon)))


ENTRY = (
    r'the portal rule "(?P<provider>[^"]+)" (?P<percent>[\d.]+)% at (?P<source>[\w ]+?)'
    rf"(?: with cap R\$ (?P<cap>{AMOUNT}))?"
    r"(?P<void> voiding with outside coupons)?"
    rf"(?: valid until (?P<day>{DAY}))? is entered"
)


@given(parsers.re(ENTRY))
@when(parsers.re(ENTRY))
def a_portal_rule_is_entered(
    world: World,
    provider: str,
    percent: str,
    source: str,
    cap: str | None,
    void: str | None,
    day: str | None,
) -> None:
    command = AddCashbackRule(
        source=source,
        provider=provider,
        kind="portal",
        percent=Decimal(percent),
        cap=None if cap is None else _money(cap),
        valid_until=None if day is None else datetime.strptime(day, "%d/%m/%Y").date(),
        void_with_outside_coupons=void is not None,
    )
    world.send(command)


@given(parsers.re(r"the own program rule (?P<percent>[\d.]+)% at (?P<source>\w+) is entered"))
def an_own_program_rule_is_entered(world: World, percent: str, source: str) -> None:
    _value_of(world.send(AddCashbackRule(source, source, "source_program", Decimal(percent))))


@given(parsers.re(r"(?P<provider>\w+) is switched off"))
@when(parsers.re(r"(?P<provider>\w+) is switched off"))
def switched_off(world: World, provider: str) -> None:
    _value_of(world.send(SetCashbackEnabled(provider, False)))


@when(parsers.re(r"(?P<provider>\w+) is switched on"))
def switched_on(world: World, provider: str) -> None:
    _value_of(world.send(SetCashbackEnabled(provider, True)))


@given("a plan is made from the stored cashback rules")
@when("a plan is made from the stored cashback rules")
def a_plan_is_made(world: World) -> None:
    world.plan()


@given("the Méliuz page is the hand-built store list")
def page_is_the_store_list(world: World) -> None:
    world.pages.serve(STORES_URL, PAGE)


@given("the Méliuz page shows Kabum at 4%")
def page_shows_kabum_at_four(world: World) -> None:
    world.pages.serve(STORES_URL, changed(PAGE, RATE_OF_KABUM, RATE_OF_KABUM.replace("3%", "4%")))


@given("the Méliuz page lists only Kabum at 3%")
def page_lists_only_kabum(world: World) -> None:
    html = f'<html><body><main><ul><li class="store">{RATE_OF_KABUM}</li></ul></main></body></html>'
    world.pages.serve(STORES_URL, html)


@given("the Méliuz page cannot be loaded")
def page_cannot_be_loaded(world: World) -> None:
    world.pages.fail(STORES_URL, ConnectorFailure(FailureKind.UNREACHABLE, f"{STORES_URL} answered HTTP 503"))


@given("the Méliuz page asks for a human check")
def page_asks_for_a_human_check(world: World) -> None:
    world.pages.fail(STORES_URL, ConnectorFailure(FailureKind.HUMAN_CHECK, f"{STORES_URL} asked for a human check"))


@given("the Méliuz page is not a store list")
def page_is_not_a_store_list(world: World) -> None:
    world.pages.serve(STORES_URL, "<html><body><main><h1>Em manutenção</h1><p>Kabum 3%</p></main></body></html>")


@given("the Méliuz page lists no stores")
def page_lists_no_stores(world: World) -> None:
    world.pages.serve(STORES_URL, "<html><body><main><ul class='store-list'></ul></main></body></html>")


@given(parsers.re(r"(?P<provider>\w+) is refreshed"))
@when(parsers.re(r"(?P<provider>\w+) is refreshed"))
def refreshed(world: World, provider: str) -> None:
    world.send(RefreshCashbackRules(provider))


@then(
    parsers.re(
        rf"pay now R\$ (?P<pay_now>{AMOUNT}), cashback R\$ (?P<cashback>{AMOUNT}), real total R\$ (?P<real>{AMOUNT})"
    )
)
def pay_now_cashback_and_real_total(world: World, pay_now: str, cashback: str, real: str) -> None:
    _, view = world.plans[-1]
    assert (view.pay_now, view.cashback, view.real_total) == (_money(pay_now), _money(cashback), _money(real))
    assert view.real_total == view.pay_now - view.cashback


@then(parsers.re(rf"cashback R\$ (?P<cashback>{AMOUNT}) and real total R\$ (?P<real>{AMOUNT})"))
def cashback_and_real_total(world: World, cashback: str, real: str) -> None:
    _, view = world.plans[-1]
    assert (view.cashback, view.real_total) == (_money(cashback), _money(real))


@then(parsers.re(rf"the first plan still shows cashback R\$ (?P<cashback>{AMOUNT})"))
def first_plan_is_a_snapshot(world: World, cashback: str) -> None:
    created, _ = world.plans[0]
    again = _value_of(world.mediator().send(GetPlan(created.buy_plan_id)))
    assert again.cashback == _money(cashback)
    assert again == world.plans[0][1]


@then(parsers.re(rf"the (?P<source>\w+) order earns R\$ (?P<amount>{AMOUNT}) from (?P<provider>\w+)$"))
def order_earns_from_one_provider(world: World, source: str, amount: str, provider: str) -> None:
    [order] = [order for order in world.plans[-1][1].source_orders if order.source == source]
    assert [(earned.provider, earned.amount) for earned in order.earned_cashback] == [(provider, _money(amount))]


@then(
    parsers.re(
        rf"the (?P<source>\w+) order earns R\$ (?P<first>{AMOUNT}) from (?P<first_provider>\w+) "
        rf"and R\$ (?P<second>{AMOUNT}) from (?P<second_provider>\w+)"
    )
)
def order_earns_from_two_providers(
    world: World, source: str, first: str, first_provider: str, second: str, second_provider: str
) -> None:
    [order] = [order for order in world.plans[-1][1].source_orders if order.source == source]
    assert [(earned.provider, earned.amount) for earned in order.earned_cashback] == [
        (first_provider, _money(first)),
        (second_provider, _money(second)),
    ]


@then(parsers.re(rf"that order's cashback is R\$ (?P<cashback>{AMOUNT})"))
def that_orders_cashback(world: World, cashback: str) -> None:
    [order] = world.plans[-1][1].source_orders
    assert order.cashback == _money(cashback)
    assert order.coupons, "the outside coupon should still be applied"


@then(
    parsers.re(
        rf"the stored rule shows (?P<percent>[\d.]+)% with cap R\$ (?P<cap>{AMOUNT}) "
        r"for (?P<provider>\w+) at (?P<source>\w+)"
    )
)
def stored_rule_shows_terms(world: World, percent: str, cap: str, provider: str, source: str) -> None:
    [view] = [view for view in world.listing(False) if (view.provider, view.source) == (provider, source)]
    assert (view.percent, view.cap, view.minimum, view.valid_until) == (Decimal(percent), _money(cap), None, None)
    assert (view.kind, view.origin, view.provider_enabled, view.version) == ("portal", "manual", True, 1)


@then(
    parsers.re(r"the rule list with history shows (?P<provider>\w+) at (?P<source>\w+) versions (?P<versions>[\d, ]+)$")
)
def history_shows_versions(world: World, provider: str, source: str, versions: str) -> None:
    wanted = [int(version) for version in versions.split(",")]
    listed = [view for view in world.listing(True) if (view.provider, view.source) == (provider, source)]
    assert [view.version for view in listed] == wanted
    assert all(view.ended_at is not None for view in listed[:-1])
    for older, newer in itertools.pairwise(listed):
        assert older.ended_at is not None
        assert older.ended_at <= newer.created_at


@then("the rule list with history is empty")
def history_is_empty(world: World) -> None:
    assert world.listing(True) == ()


@then(parsers.re(r"the current rule list shows (?P<provider>\w+) at (?P<source>\w+) as switched off"))
def current_list_shows_switched_off(world: World, provider: str, source: str) -> None:
    [view] = [view for view in world.listing(False) if (view.provider, view.source) == (provider, source)]
    assert view.provider_enabled is False


@then(parsers.re(r"the current rule list still shows (?P<provider>\w+) at (?P<source>\w+)"))
def current_list_still_shows(world: World, provider: str, source: str) -> None:
    assert [(view.provider, view.source) for view in world.listing(False)] == [(provider, source)]


@then(
    parsers.re(
        r"the current rule list shows (?P<provider>\w+) at (?P<source>\w+) (?P<percent>[\d.]+)%"
        r"(?: and (?P<provider2>\w+) at (?P<source2>\w+) (?P<percent2>[\d.]+)%)?$"
    )
)
def current_list_shows_rates(
    world: World,
    provider: str,
    source: str,
    percent: str,
    provider2: str | None,
    source2: str | None,
    percent2: str | None,
) -> None:
    wanted = [(source, provider, Decimal(percent))]
    if provider2 is not None and source2 is not None and percent2 is not None:
        wanted.append((source2, provider2, Decimal(percent2)))
    assert [(view.source, view.provider, view.percent) for view in world.listing(False)] == sorted(wanted)


@then(parsers.re(r"the switch change log has (?P<count>\d+) entr(?:y|ies)"))
def switch_log_has(world: World, count: str) -> None:
    with world.engine.connect() as connection:
        rows = connection.execute(text("SELECT enabled FROM cashback_provider_changes ORDER BY id")).scalars().all()
    assert len(rows) == int(count)
    assert rows == [0, 1][: len(rows)] or rows == [0] * len(rows)


@then(parsers.re("the entry is refused as an invalid rule"))
def refused_as_invalid(world: World) -> None:
    assert isinstance(world.last, Err)
    assert isinstance(world.last.error, InvalidCashbackRule)


@then("the entry is refused as an unknown source")
def refused_as_unknown_source(world: World) -> None:
    assert isinstance(world.last, Err)
    assert isinstance(world.last.error, UnknownCashbackSource)


@then(
    parsers.re(
        r"the refresh added (?P<added>\d+), changed (?P<changed>\d+), unchanged (?P<unchanged>\d+), "
        r"ended (?P<ended>\d+), skipped (?P<skipped>\d+), ignored (?P<ignored>\d+), unreadable (?P<unreadable>\d+)"
    )
)
def refresh_counts(
    world: World, added: str, changed: str, unchanged: str, ended: str, skipped: str, ignored: str, unreadable: str
) -> None:
    assert world.last == Ok(
        CashbackRefreshSummary(
            added=int(added),
            changed=int(changed),
            unchanged=int(unchanged),
            ended=int(ended),
            skipped_manual=int(skipped),
            ignored_stores=int(ignored),
            unreadable=int(unreadable),
        )
    )


@then(parsers.re(r"the refresh failed as (?P<kind>[a-z_]+)$"))
def refresh_failed(world: World, kind: str) -> None:
    assert isinstance(world.last, Err)
    assert isinstance(world.last.error, CashbackProviderFailed)
    assert world.last.error.kind == kind


@then("the refresh failed as an unknown portal")
def refresh_failed_unknown_portal(world: World) -> None:
    assert isinstance(world.last, Err)
    assert isinstance(world.last.error, UnknownCashbackPortal)


@then("the failure holds no page content")
def failure_holds_no_page_content(world: World) -> None:
    assert isinstance(world.last, Err)
    assert isinstance(world.last.error, CashbackProviderFailed)
    message = world.last.error.message
    assert "<" not in message
    assert "Loja Desconhecida" not in message
    assert "2,5%" not in message


def _money(us_formatted_amount: str) -> Money:
    return Money.of(Decimal(us_formatted_amount.replace(",", "")))


def _text_of(us_formatted_amount: str) -> str:
    return str(_money(us_formatted_amount).amount)


def _moment(day_first_text: str) -> datetime:
    return datetime.strptime(day_first_text, "%d/%m/%Y %H:%M").replace(tzinfo=BUSINESS_TIME_ZONE)


def _value_of[T](result: Result[T, object]) -> T:
    match result:
        case Ok(value):
            return value
        case Err(error):
            raise AssertionError(f"expected Ok, got {error}")
    raise AssertionError("unreachable")
