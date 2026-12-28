import json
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
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import CouponVerified, VerifyCoupon
from cava.core.discounts.application.queries.list_coupons import CouponView, ListCoupons
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.infrastructure.fixture.planning_fixture import parse_planning_fixture
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryOfferCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("coupon_lifecycle.feature")

MOMENT = r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}"
CODE = r"(?P<code>[A-Z0-9]+)"
AMOUNT = r"[\d,.]+"


@dataclass
class World:
    engine: Engine
    clock: FakeClock
    ids: dict[str, UUID] = field(default_factory=dict)
    subtotals: dict[str, str] = field(default_factory=dict)
    verified: CouponVerified | None = None
    plan: BuyPlanView | None = None

    def mediator(self) -> Mediator:
        return build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=InMemoryOfferCatalog((), (), (), ()),
            coupon_catalog=build_stored_coupon_catalog(self.engine),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({}),
        )

    def view_of(self, code: str) -> CouponView:
        listed = _value_of(self.mediator().send(ListCoupons()))
        [view] = [view for view in listed if view.code == code]
        return view


@pytest.fixture
def world(tmp_path: Path) -> World:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return World(engine, FakeClock(datetime(2026, 12, 1, 8, 0, tzinfo=BUSINESS_TIME_ZONE)))


@given(
    parsers.re(
        rf"a (?P<first>\w+) order subtotal R\$ (?P<first_amount>{AMOUNT}) PIX "
        rf"and a (?P<second>\w+) order subtotal R\$ (?P<second_amount>{AMOUNT}) PIX"
    )
)
def two_orders(world: World, first: str, first_amount: str, second: str, second_amount: str) -> None:
    world.subtotals = {first: _money(first_amount).amount.__str__(), second: _money(second_amount).amount.__str__()}


@given(
    parsers.re(
        rf'{CODE} worth R\$ (?P<amount>{AMOUNT}) at (?P<source>\w+) added on (?P<moment>{MOMENT}) by "(?P<who>[^"]+)"'
    )
)
def coupon_added(world: World, code: str, amount: str, source: str, moment: str, who: str) -> None:
    world.clock.set(_moment(moment))
    command = AddCoupon(source=source, code=code, amount=_money(amount).amount, recorded_by=who)
    world.ids[code] = _value_of(world.mediator().send(command))


@given(parsers.re(rf'"(?P<who>[^"]+)" verified {CODE} on (?P<moment>{MOMENT})'))
def coupon_verified_on(world: World, who: str, code: str, moment: str) -> None:
    world.clock.set(_moment(moment))
    _value_of(world.mediator().send(VerifyCoupon(world.ids[code], who)))


@given(parsers.re(rf'"(?P<who>[^"]+)" marked {CODE} as failed on (?P<moment>{MOMENT})'))
def coupon_failed_on(world: World, who: str, code: str, moment: str) -> None:
    world.clock.set(_moment(moment))
    _value_of(world.mediator().send(MarkCouponFailed(world.ids[code], who)))


@given(parsers.re(rf"the clock is (?P<moment>{MOMENT})"))
@when(parsers.re(rf"the clock is (?P<moment>{MOMENT})"))
def the_clock_is(world: World, moment: str) -> None:
    world.clock.set(_moment(moment))


@when(parsers.re(rf'"(?P<who>[^"]+)" verifies {CODE}'))
def verify_coupon(world: World, who: str, code: str) -> None:
    world.verified = _value_of(world.mediator().send(VerifyCoupon(world.ids[code], who)))


@when(parsers.re(rf'"(?P<who>[^"]+)" marks {CODE} as failed with the note "(?P<note>[^"]+)"'))
def mark_coupon_failed(world: World, who: str, code: str, note: str) -> None:
    _value_of(world.mediator().send(MarkCouponFailed(world.ids[code], who, note)))


@when("a plan is made")
def make_a_plan(world: World) -> None:
    now = world.clock.now()
    seen_at = (now - timedelta(minutes=10)).isoformat()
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


@then(
    parsers.re(rf"{CODE} is verified from (?P<start>{MOMENT}) until (?P<end>{MOMENT})"),
)
def is_verified_between(world: World, code: str, start: str, end: str) -> None:
    assert world.verified is not None
    assert world.verified.coupon_id == world.ids[code]
    assert world.verified.verified_at == _moment(start)
    assert world.verified.verified_until == _moment(end)


@then(parsers.re(rf"the coupon list shows {CODE} as (?P<state>verified|unverified|failed)$"))
def list_shows_state(world: World, code: str, state: str) -> None:
    assert world.view_of(code).verification == state


@then(
    parsers.re(rf"the coupon list shows {CODE} as unverified, verified on (?P<start>{MOMENT}) until (?P<end>{MOMENT})")
)
def list_shows_a_lapsed_verification(world: World, code: str, start: str, end: str) -> None:
    view = world.view_of(code)
    assert view.verification == "unverified"
    assert view.verified_at == _moment(start)
    assert view.verified_until == _moment(end)


@then(
    parsers.re(
        rf'the history of {CODE} ends with failed by "(?P<who>[^"]+)" on (?P<moment>{MOMENT}) '
        r'with the note "(?P<note>[^"]+)"'
    )
)
def history_ends_with_a_failure(world: World, code: str, who: str, moment: str, note: str) -> None:
    last = world.view_of(code).history[-1]
    assert (last.kind, last.by, last.at, last.note) == ("failed", who, _moment(moment), note)


@then(parsers.re(rf'the history of {CODE} has 1 event, added by "(?P<who>[^"]+)" on (?P<moment>{MOMENT})'))
def history_has_only_the_addition(world: World, code: str, who: str, moment: str) -> None:
    [event] = world.view_of(code).history
    assert (event.kind, event.by, event.at) == ("added", who, _moment(moment))


@then(parsers.re(rf"the history of {CODE} has the events (?P<kinds>[a-z, ]+)$"))
def history_has_the_events(world: World, code: str, kinds: str) -> None:
    assert [event.kind for event in world.view_of(code).history] == [kind.strip() for kind in kinds.split(",")]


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
    assert world.plan.pay_now == Money.total(order.subtotal + order.shipping for order in orders) - _money(primary)
    assert world.plan.optimistic_pay_now == Money.total(
        order.subtotal + order.optimistic.shipping for order in orders
    ) - _money(optimistic)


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
