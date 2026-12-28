import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator, build_stored_coupon_catalog
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.discounts.application.commands.collect_coupons import CollectCoupons, CouponCollectionReport
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.ports.coupon_provider import CouponProvider, CouponProviderInfo
from cava.core.discounts.application.queries.list_coupons import CouponView, ListCoupons
from cava.core.discounts.infrastructure.providers.pichau.pichau_coupon_provider import (
    PICHAU_PROMOTIONS,
    PichauCouponProvider,
)
from cava.core.discounts.infrastructure.providers.pichau.pichau_promotions_page import PROMOTIONS_URL
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.infrastructure.fixture.planning_fixture import parse_planning_fixture
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryOfferCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.conftest import changed, pichau_promotions_page

scenarios("scraped_coupons.feature")

MOMENT = r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}"
CODE = r"(?P<code>[A-Z0-9]+)"
AMOUNT = r"[\d,.]+"


class OnePage:
    def __init__(self) -> None:
        self.html = pichau_promotions_page()

    def read(self, url: str, wait_for: str | None = None) -> Result[LoadedPage, ConnectorFailure]:
        assert url == PROMOTIONS_URL
        return Ok(LoadedPage(url, url, 200, self.html, datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)))

    def run(self, script: CalculatorScript) -> Result[LoadedPage, ConnectorFailure]:
        raise AssertionError("this test reads no calculator")


class SavedPromotions:
    def __init__(self, page: OnePage) -> None:
        self._page = page

    def providers(self) -> tuple[CouponProviderInfo, ...]:
        return (PICHAU_PROMOTIONS,)

    @contextmanager
    def open(self, provider_id: str) -> Iterator[CouponProvider]:
        yield PichauCouponProvider(self._page)


@dataclass
class World:
    engine: Engine
    clock: FakeClock
    page: OnePage = field(default_factory=OnePage)
    report: CouponCollectionReport | None = None
    subtotals: dict[str, str] = field(default_factory=dict)
    plan: BuyPlanView | None = None

    def mediator(self) -> Mediator:
        return build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=InMemoryOfferCatalog((), (), (), ()),
            coupon_catalog=build_stored_coupon_catalog(self.engine),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({}),
            coupon_providers=SavedPromotions(self.page),
        )

    def coupons(self) -> tuple[CouponView, ...]:
        return _value_of(self.mediator().send(ListCoupons()))

    def view_of(self, code: str) -> CouponView:
        [view] = [view for view in self.coupons() if view.code == code]
        return view

    def collect(self) -> None:
        [self.report] = _value_of(self.mediator().send(CollectCoupons())).reports

    def id_of(self, code: str) -> UUID:
        return self.view_of(code).coupon_id


@pytest.fixture
def world(tmp_path: Path) -> World:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return World(engine, FakeClock(datetime(2026, 12, 1, 8, 0, tzinfo=BUSINESS_TIME_ZONE)))


@given("the saved Pichau promotions page")
def saved_page(world: World) -> None:
    world.page.html = pichau_promotions_page()


@given(parsers.re(rf'the Pichau promotions page lists {CODE} as "(?P<text>[^"]+)"'))
def page_with_a_card(world: World, code: str, text: str) -> None:
    card = f'<li data-cy="coupon-card"><strong data-cy="coupon-code">{code}</strong><p>{text}</p></li>'
    world.page.html = changed(
        pichau_promotions_page(),
        '<li data-cy="coupon-card">\n      <strong data-cy="coupon-code">PICH5</strong>\n'
        "      <p>5% em hardware</p>\n    </li>",
        card,
    )


@given("the Pichau promotions page is not a promotions page")
def page_not_promotions(world: World) -> None:
    world.page.html = pichau_promotions_page("unreadable")


@given("the Pichau promotions page says there are no coupons")
def page_without_coupons(world: World) -> None:
    world.page.html = pichau_promotions_page("empty")


@given(parsers.re(rf"a (?P<source>\w+) order subtotal R\$ (?P<amount>{AMOUNT}) PIX"))
def an_order(world: World, source: str, amount: str) -> None:
    world.subtotals = {source: str(_money(amount).amount)}


@given(parsers.re(rf"the clock is (?P<moment>{MOMENT})"))
def the_clock_is(world: World, moment: str) -> None:
    world.clock.set(_moment(moment))


@given("the coupons of Pichau promotions were collected")
@when("the coupons of Pichau promotions are collected")
def collect_coupons(world: World) -> None:
    world.collect()


@given(parsers.re(rf'"(?P<who>[^"]+)" marked {CODE} as failed on (?P<moment>{MOMENT})'))
def marked_failed(world: World, who: str, code: str, moment: str) -> None:
    world.clock.set(_moment(moment))
    _value_of(world.mediator().send(MarkCouponFailed(world.id_of(code), who)))


@given(parsers.re(rf'"(?P<who>[^"]+)" verified {CODE} on (?P<moment>{MOMENT})'))
def verified_on(world: World, who: str, code: str, moment: str) -> None:
    world.clock.set(_moment(moment))
    _value_of(world.mediator().send(VerifyCoupon(world.id_of(code), who)))


@when("a plan is made")
def make_a_plan(world: World) -> None:
    seen_at = (world.clock.now() - timedelta(minutes=10)).isoformat()
    lines = [
        {"label": f"Pedido {source}", "quantity": 1, "accepted_products": [f"pedido-{source.lower()}"]}
        for source in world.subtotals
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
        for source, amount in world.subtotals.items()
    ]
    document = {
        "shopping_list": {"name": "Lista de aceitação", "lines": lines},
        "order_groups": [{"source": source, "shipping_fee": "0.00"} for source in world.subtotals],
        "offers": offers,
    }
    fixture = _value_of(parse_planning_fixture(json.dumps(document)))
    mediator = build_mediator(
        engine=world.engine,
        clock=world.clock,
        offer_catalog=fixture.offer_catalog,
        coupon_catalog=build_stored_coupon_catalog(world.engine),
        cashback_catalog=fixture.cashback_catalog,
        source_connectors=InMemorySourceConnectors({}),
    )
    created = _value_of(mediator.send(fixture.create_buy_plan))
    world.plan = _value_of(mediator.send(GetPlan(created.buy_plan_id)))


@then(parsers.re(r"the report says (?P<added>\d+) added and (?P<seen>\d+) seen again"))
def report_counts(world: World, added: str, seen: str) -> None:
    assert world.report is not None
    assert (world.report.added, world.report.seen_again) == (int(added), int(seen))
    assert world.report.failure_kind is None


@then(parsers.re(r'the report failed as "(?P<kind>[a-z_]+)"'))
def report_failure(world: World, kind: str) -> None:
    assert world.report is not None
    assert world.report.failure_kind == kind
    assert (world.report.added, world.report.seen_again) == (0, 0)


@then(parsers.re(r"the coupon list has exactly (?P<count>\d+) coupons?"))
def list_size(world: World, count: str) -> None:
    assert len(world.coupons()) == int(count)


@then(
    parsers.re(
        rf'{CODE} is a (?P<source>\w+) coupon of (?P<percent>\d+) percent, scraped from "(?P<origin>[^"]+)" '
        r"and unverified"
    )
)
def coupon_terms(world: World, code: str, source: str, percent: str, origin: str) -> None:
    view = world.view_of(code)
    assert (view.source, view.seller) == (source, None)
    assert (view.discount_kind, view.percent) == ("percent", Decimal(percent))
    assert (view.provenance, view.origin, view.verification) == ("scraped", origin, "unverified")


@then(parsers.re(rf"the eligibility of {CODE} is unknown and it has no product list"))
def eligibility_unknown(world: World, code: str) -> None:
    view = world.view_of(code)
    assert view.eligibility_known is False
    assert view.eligible_product_ids is None


@then(parsers.re(rf"the eligibility of {CODE} is known"))
def eligibility_known(world: World, code: str) -> None:
    assert world.view_of(code).eligibility_known is True


@then(parsers.re(rf"{CODE} was first and last seen on (?P<moment>{MOMENT})"))
def first_and_last_seen(world: World, code: str, moment: str) -> None:
    view = world.view_of(code)
    assert view.first_seen_at == view.last_seen_at == _moment(moment)


@then(parsers.re(rf"{CODE} was first seen on (?P<first>{MOMENT}) and last seen on (?P<last>{MOMENT})"))
def seen_between(world: World, code: str, first: str, last: str) -> None:
    view = world.view_of(code)
    assert (view.first_seen_at, view.last_seen_at) == (_moment(first), _moment(last))


@then(parsers.re(rf"{CODE} was verified on (?P<moment>{MOMENT})"))
def verified_at(world: World, code: str, moment: str) -> None:
    assert world.view_of(code).verified_at == _moment(moment)


@then(parsers.re(rf'the history of {CODE} has 1 event, added by "(?P<who>[^"]+)"'))
def history_has_only_the_addition(world: World, code: str, who: str) -> None:
    [event] = world.view_of(code).history
    assert (event.kind, event.by) == ("added", who)


@then(parsers.re(rf"the coupon list shows {CODE} as (?P<state>verified|unverified|failed)$"))
def list_shows_state(world: World, code: str, state: str) -> None:
    assert world.view_of(code).verification == state


@then(
    parsers.re(
        rf"the primary discount is R\$ (?P<primary>{AMOUNT}) "
        rf"and the optimistic discount is R\$ (?P<optimistic>{AMOUNT})"
    )
)
def discounts_of_the_plan(world: World, primary: str, optimistic: str) -> None:
    assert world.plan is not None
    orders = world.plan.source_orders
    assert Money.total(order.discount for order in orders) == _money(primary)
    assert Money.total(order.optimistic.discount for order in orders) == _money(optimistic)


def _money(us_formatted_amount: str) -> Money:
    return Money.of(Decimal(us_formatted_amount.replace(",", "")))


def _moment(day_first_text: str) -> datetime:
    return datetime.strptime(day_first_text, "%d/%m/%Y %H:%M").replace(tzinfo=BUSINESS_TIME_ZONE)


def _value_of[T](result: Result[T, object]) -> T:
    match result:
        case Ok(value):
            return value
        case Err(error):
            raise AssertionError(f"expected Ok, got {error}")
    raise AssertionError("unreachable")
