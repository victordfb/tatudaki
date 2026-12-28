import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine

from cava.app.composition_root import (
    build_collected_offer_catalog,
    build_mediator,
    build_recorded_shipping_estimates,
    build_stored_coupon_catalog,
)
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.listing import Listing, ListingId
from cava.core.collection.domain.listing_details import Condition as ListingCondition
from cava.core.collection.domain.listing_details import Seller
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.collection.infrastructure.persistence.sqlite_listing_repository import SqliteListingRepository
from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.queries.list_coupons import CouponView, ListCoupons
from cava.core.monitoring.infrastructure.planning_scope import PlanningSavedLists
from cava.core.monitoring.infrastructure.purchasing_open_lists import (
    PurchasingOpenPurchaseLists,
    ReplannableSavedLists,
)
from cava.core.planning.application.commands.replan_remaining import ReplanRemaining
from cava.core.planning.application.commands.replan_shopping_list import ReplanShoppingList
from cava.core.planning.domain.buy_plan import AppliedCoupon, BuyPlan, BuyPlanId, PlannedItem, SourceOrder
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.offer import Offer, OfferId, ShippingBasis, ShippingRule
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.source_shipping import SourceShippingEstimate
from cava.core.planning.domain.values import (
    Condition,
    OrderGroup,
    PaymentMethod,
    PlanningMode,
    ProductId,
    Quantity,
)
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryOfferCatalog,
)
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import (
    SqliteShoppingListRepository,
)
from cava.core.purchasing.application.commands.dismiss_purchase_list import DismissPurchaseList
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.purchasing.application.commands.record_arrival import RecordArrival
from cava.core.purchasing.application.commands.record_purchase import PurchaseRecorded, RecordPurchase
from cava.core.purchasing.application.queries.get_purchase_status import GetPurchaseStatus, PurchaseStatusView
from cava.core.purchasing.application.queries.list_purchase_lists import ListPurchaseLists
from cava.core.purchasing.domain.purchase import PurchaseId
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_repository import SqlitePurchaseRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("purchase_tracking.feature")

MOMENT = r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}"
DAY = r"\d{2}/\d{2}/\d{4}"
AMOUNT = r"-?[\d,.]+"
PEOPLE = r'"(?P<who>[^"]+)"'


@dataclass
class World:
    engine: Engine
    clock: FakeClock
    list_ids: dict[str, uuid.UUID] = field(default_factory=dict)
    rows: list[dict[str, str]] = field(default_factory=list)
    original_plans: dict[tuple[str, int], BuyPlan] = field(default_factory=dict)
    coupon_ids: dict[str, uuid.UUID] = field(default_factory=dict)
    limited_offer_id: str | None = None
    estimate: SourceShippingEstimate | None = None
    outcome: Result[Any, Any] | None = None
    record: PurchaseRecorded | None = None

    def mediator(self) -> Mediator:
        seen_at = self.clock.now() - timedelta(hours=1)
        offers = {
            offer.offer_id: offer
            for row in self.rows
            if (offer := _offer_of(row, seen_at, self.limited_offer_id)) is not None
        }
        groups = {row["source"]: Money.of(_decimal(row["shipping"])) for row in self.rows}
        rules = tuple(ShippingRule(OrderGroup(source), fee) for source, fee in groups.items())
        return build_mediator(
            engine=self.engine,
            clock=self.clock,
            offer_catalog=InMemoryOfferCatalog(tuple(offers.values()), rules),
            coupon_catalog=build_stored_coupon_catalog(self.engine),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({}),
        )

    def send(self, request: Any) -> Result[Any, Any]:
        result: Result[Any, Any] = self.mediator().send(request)
        return result

    def status(self, name: str) -> PurchaseStatusView:
        view: PurchaseStatusView = _value_of(self.send(GetPurchaseStatus(self.list_ids[name])))
        return view

    def plan(self, name: str, version: int) -> BuyPlan:
        return SqliteBuyPlanRepository(self.engine).list_for(ShoppingListId(self.list_ids[name]))[version - 1]

    def coupon(self, code: str) -> CouponView:
        coupons: tuple[CouponView, ...] = _value_of(self.send(ListCoupons()))
        [view] = [view for view in coupons if view.code == code]
        return view


@pytest.fixture
def world(tmp_path: Path) -> World:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return World(engine, FakeClock(datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)))


class _AsHandler:
    """Lets a monitoring adapter send its query through the mediator."""

    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def handle(self, request: Any) -> Any:
        return self._mediator.send(request)


def _decimal(text: str) -> Decimal:
    return Decimal(text.replace(",", ""))


def _money(text: str) -> Money:
    return Money.of(_decimal(text))


def _moment(text: str) -> datetime:
    return datetime.strptime(text, "%d/%m/%Y %H:%M").replace(tzinfo=BUSINESS_TIME_ZONE)


def _day(text: str) -> date:
    return datetime.strptime(text, "%d/%m/%Y").date()


def _value_of[T](result: Result[T, object]) -> T:
    match result:
        case Ok(value):
            return value
        case Err(error):
            raise AssertionError(f"expected Ok, got {error}")
    raise AssertionError("unreachable")


def _error_of(result: Result[object, Any] | None) -> object:
    assert isinstance(result, Err), f"expected an error, got {result}"
    return result.error


def _product_of(item: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, item))


def _offer_id_of(row: dict[str, str], limited_offer_id: str | None) -> str:
    if row.get("offer") == "limited":
        assert limited_offer_id is not None, "the scenario gave no limited listing"
        return limited_offer_id
    return f"{row['source'].lower()}-{row['item'].lower()}"


def _offer_of(row: dict[str, str], seen_at: datetime, limited_offer_id: str | None) -> Offer | None:
    if row.get("offer") == "limited":
        return None
    return Offer(
        offer_id=OfferId(_offer_id_of(row, limited_offer_id)),
        product_id=ProductId(_product_of(row["item"])),
        order_group=OrderGroup(row["source"]),
        condition=Condition.NEW,
        unit_prices={PaymentMethod.CARD: _money(row["unit price"])},  # type: ignore[arg-type]
        stock=None,
        per_customer_limit=None,
        seen_at=seen_at,
        expected_arrival=None,
    )


def _rows_of(datatable: list[list[str]]) -> list[dict[str, str]]:
    header, *body = datatable
    return [dict(zip(header, row, strict=True)) for row in body]


def _order_of(row: dict[str, str], limited_offer_id: str | None, coupon: tuple[str, str] | None = None) -> SourceOrder:
    item = PlannedItem(
        line_number=int(row["line"]),
        line_label=row["item"],
        product_id=ProductId(_product_of(row["item"])),
        offer_id=OfferId(_offer_id_of(row, limited_offer_id)),
        payment_method=PaymentMethod.CARD,
        quantity=Quantity(int(row["units"])),
        unit_price=_money(row["unit price"]),
        refs=(f"ref-{row['line']}",),
    )
    coupons = () if coupon is None else (AppliedCoupon(CouponCode(coupon[0]), _money(coupon[1])),)
    return SourceOrder(OrderGroup(row["source"]), (item,), _money(row["shipping"]), coupons=coupons)


def _store_list(
    world: World, name: str, rows: list[dict[str, str]], plan_dates: list[datetime], mode: PlanningMode
) -> None:
    drafts = [
        LineDraft(row["item"], int(row["units"]), (_product_of(row["item"]),), False, (f"ref-{row['line']}",))
        for row in rows
    ]
    created = ShoppingList.create(ShoppingListId.new(), name, mode, drafts, plan_dates[0] - timedelta(days=1))
    shopping_list = _value_of(created)
    SqliteShoppingListRepository(world.engine).add(shopping_list)
    world.list_ids[name] = shopping_list.shopping_list_id.value
    world.rows.extend(rows)
    buy_plans = SqliteBuyPlanRepository(world.engine)
    for version, made_at in enumerate(plan_dates, start=1):
        orders = [_order_of(row, world.limited_offer_id) for row in rows]
        kept = orders[:1] if version == 1 and len(plan_dates) > 1 else orders
        plan = BuyPlan(BuyPlanId.new(), shopping_list.shopping_list_id, made_at, tuple(kept))
        buy_plans.add(plan)
        world.original_plans[(name, version)] = plan


@given(parsers.re(rf"the clock is (?P<moment>{MOMENT})"))
def the_clock_is(world: World, moment: str) -> None:
    world.clock.set(_moment(moment))


@given(
    parsers.re(
        rf'the saved list "(?P<name>[^"]+)" has plan v1 made on (?P<first>{MOMENT}) '
        rf"and plan v2 made on (?P<second>{MOMENT}) with the orders:"
    )
)
def a_list_with_two_plans(world: World, name: str, first: str, second: str, datatable: list[list[str]]) -> None:
    _store_list(world, name, _rows_of(datatable), [_moment(first), _moment(second)], PlanningMode.PURCHASE)


@given(parsers.re(rf'the saved list "(?P<name>[^"]+)" has one plan made on (?P<moment>{MOMENT}) with the orders:'))
def a_list_with_one_plan(world: World, name: str, moment: str, datatable: list[list[str]]) -> None:
    _store_list(world, name, _rows_of(datatable), [_moment(moment)], PlanningMode.PURCHASE)


@given(parsers.re(rf'the quote list "(?P<name>[^"]+)" has one plan made on (?P<moment>{MOMENT}) with the orders:'))
def a_quote_list(world: World, name: str, moment: str, datatable: list[list[str]]) -> None:
    _store_list(world, name, _rows_of(datatable), [_moment(moment)], PlanningMode.QUOTE)


@given(parsers.re(r"a Kabum listing limited to (?P<limit>\d+) unit per customer"))
def a_limited_listing(world: World, limit: str) -> None:
    listing_id = ListingId.new()
    SqliteListingRepository(world.engine).save(
        Listing(
            listing_id=listing_id,
            source_id=SourceId("kabum"),
            external_id=str(listing_id.value),
            seller=Seller("kabum", "Kabum"),
            url="https://kabum.example/gpu",
            title="GPU",
            condition=ListingCondition.NEW,
            per_customer_limit=int(limit),
        )
    )
    world.limited_offer_id = str(listing_id.value)


@given(parsers.re(r'plan v3 of "(?P<name>[^"]+)" applies (?P<code>[A-Z0-9]+) to order 1'))
def a_plan_that_applies_a_coupon(world: World, name: str, code: str) -> None:
    rows = [row for row in world.rows if row["item"] in {"Ryzen", "RAM", "SSD"}]
    orders = [_order_of(row, None, (code, "150.00") if row["order"] == "1" else None) for row in rows]
    shopping_list_id = ShoppingListId(world.list_ids[name])
    SqliteBuyPlanRepository(world.engine).add(
        BuyPlan(
            BuyPlanId.new(), shopping_list_id, datetime(2026, 12, 22, 10, 0, tzinfo=BUSINESS_TIME_ZONE), tuple(orders)
        )
    )


@given(parsers.re(rf'the list "(?P<name>[^"]+)" is marked "para comprar" by {PEOPLE}'))
def the_list_is_marked(world: World, name: str, who: str) -> None:
    _value_of(world.send(MarkListToBuy(world.list_ids[name], who)))


@given(
    parsers.re(
        rf"(?P<code>[A-Z0-9]+) worth R\$ (?P<amount>{AMOUNT}) at (?P<source>\w+) added on (?P<moment>{MOMENT}) "
        rf"by {PEOPLE}"
    )
)
def a_coupon_added(world: World, code: str, amount: str, source: str, moment: str, who: str) -> None:
    now = world.clock.now()
    world.clock.set(_moment(moment))
    world.coupon_ids[code] = _value_of(
        world.send(AddCoupon(source=source, code=code, amount=_decimal(amount), recorded_by=who))
    )
    world.clock.set(now)


@given(parsers.re(rf"{PEOPLE} verified (?P<code>[A-Z0-9]+) on (?P<moment>{MOMENT})"))
def a_coupon_verified(world: World, who: str, code: str, moment: str) -> None:
    now = world.clock.now()
    world.clock.set(_moment(moment))
    _value_of(world.send(VerifyCoupon(world.coupon_ids[code], who)))
    world.clock.set(now)


def _record_command(
    world: World, name: str, order: str, version: str, paid: str, rest: str, who: str
) -> RecordPurchase:
    plan = world.plan(name, int(version))
    placed = re.search(rf"placed on ({MOMENT})", rest)
    tracking = re.search(r'with tracking "([^"]*)"', rest)
    shipping = re.search(rf"with shipping paid R\$ ({AMOUNT})", rest)
    codes = re.search(r"using ([A-Z0-9, ]+)$", rest)
    return RecordPurchase(
        plan_id=plan.buy_plan_id.value,
        order_number=int(order),
        amount_paid=_money(paid),
        recorded_by=who,
        placed_at=None if placed is None else _moment(placed.group(1)),
        tracking=None if tracking is None else tracking.group(1),
        shipping_paid=None if shipping is None else _money(shipping.group(1)),
        coupon_codes=None if codes is None else tuple(code.strip() for code in codes.group(1).split(",")),
    )


RECORD = (
    rf"{PEOPLE} (?P<verb>records|recorded|tries to record) order (?P<order>\d+) of plan v(?P<version>\d+) "
    rf'of "(?P<name>[^"]+)" paid R\$ (?P<paid>{AMOUNT})(?P<rest>.*)'
)


@given(parsers.re(RECORD))
@when(parsers.re(RECORD))
def records_an_order(
    world: World, who: str, verb: str, order: str, version: str, name: str, paid: str, rest: str
) -> None:
    del verb
    world.outcome = world.send(_record_command(world, name, order, version, paid, rest, who))
    if isinstance(world.outcome, Ok):
        world.record = world.outcome.value


@given(parsers.re(rf'{PEOPLE} asks to re-plan the remaining of "(?P<name>[^"]+)"'))
@when(parsers.re(rf'{PEOPLE} asks to re-plan the remaining of "(?P<name>[^"]+)"'))
def asks_to_replan_the_remaining(world: World, who: str, name: str) -> None:
    del who
    world.outcome = world.send(ReplanRemaining(world.list_ids[name]))
    _value_of(world.outcome)


@when(parsers.re(rf'{PEOPLE} dismisses the list "(?P<name>[^"]+)" with the reason "(?P<reason>[^"]+)"'))
def dismisses_the_list(world: World, who: str, name: str, reason: str) -> None:
    _value_of(world.send(DismissPurchaseList(world.list_ids[name], reason, who)))


@when(parsers.re(rf'{PEOPLE} tries to mark the list "(?P<name>[^"]+)"'))
def tries_to_mark(world: World, who: str, name: str) -> None:
    world.outcome = world.send(MarkListToBuy(world.list_ids[name], who))


@when(parsers.re(rf'{PEOPLE} records that order (?P<order>\d+) of "(?P<name>[^"]+)" arrived on (?P<day>{DAY})'))
def records_an_arrival(world: World, who: str, order: str, name: str, day: str) -> None:
    purchase_id = world.status(name).orders[int(order) - 1].purchase_id
    assert purchase_id is not None
    _value_of(world.send(RecordArrival(purchase_id, _day(day), who)))


@given(
    parsers.re(
        rf"the Kabum shipping estimate is R\$ (?P<fee>{AMOUNT}) with (?P<handling>\d+) handling days "
        r"and (?P<shipping>\d+) shipping days"
    )
)
def the_estimate_table(world: World, fee: str, handling: str, shipping: str) -> None:
    world.estimate = SourceShippingEstimate("Kabum", _money(fee), int(handling), int(shipping))


@given(
    parsers.re(
        r"(?P<count>\w+) Kabum orders were recorded, paid R\$ (?P<paid>[\d,.]+) each, "
        r"with shipping paid (?P<fees>.+)$"
    )
)
def some_kabum_orders(world: World, count: str, paid: str, fees: str) -> None:
    del count
    amounts = re.findall(r"R\$ ([\d,.]+)", fees)
    for number, fee in enumerate(amounts, start=1):
        name = f"Kabum {number}"
        row = {
            "order": "1",
            "source": "Kabum",
            "line": "1",
            "item": f"Peça {number}",
            "units": "1",
            "unit price": "970.00",
            "shipping": "30.00",
        }
        _store_list(
            world, name, [row], [datetime(2026, 12, 10, 10, 0, tzinfo=BUSINESS_TIME_ZONE)], PlanningMode.PURCHASE
        )
        _value_of(world.send(MarkListToBuy(world.list_ids[name], "victor")))
        placed = datetime(2026, 12, 14, 9, 0, tzinfo=BUSINESS_TIME_ZONE) + timedelta(minutes=number)
        command = RecordPurchase(
            world.plan(name, 1).buy_plan_id.value,
            1,
            _money(paid),
            "victor",
            placed_at=placed,
            shipping_paid=_money(fee),
        )
        _value_of(world.send(command))


@given(
    parsers.re(r"their arrivals were recorded after (?P<first>\d+), (?P<second>\d+) and (?P<third>\d+) business days")
)
def their_arrivals(world: World, first: str, second: str, third: str) -> None:
    arrivals = {"3": date(2026, 12, 17), "4": date(2026, 12, 18), "5": date(2026, 12, 21)}
    for number, days in enumerate((first, second, third), start=1):
        purchase_id = world.status(f"Kabum {number}").orders[0].purchase_id
        assert purchase_id is not None
        result = _value_of(world.send(RecordArrival(purchase_id, arrivals[days], "ana")))
        assert result.arrival_business_days == int(days)


@then(
    parsers.re(
        rf'the deviation of order (?P<order>\d+) of "(?P<name>[^"]+)" '
        rf"is R\$ (?P<amount>{AMOUNT}) and (?P<percent>-?[\d.]+)%"
    )
)
def the_deviation_is(world: World, order: str, name: str, amount: str, percent: str) -> None:
    view = world.status(name).orders[int(order) - 1]
    assert (view.deviation_amount, view.deviation_percent) == (_money(amount), Decimal(percent))
    assert view.purchase_id is not None
    stored = SqlitePurchaseRepository(world.engine).get(PurchaseId(view.purchase_id))
    assert stored is not None
    assert (stored.deviation.amount, stored.deviation.percent) == (_money(amount), Decimal(percent))


@then(parsers.re(r'the list "(?P<name>[^"]+)" is (?P<state>frozen|not frozen)$'))
def the_list_is_frozen(world: World, name: str, state: str) -> None:
    assert world.status(name).frozen is (state == "frozen")
    [row] = [
        view for view in _value_of(world.send(ListPurchaseLists())) if view.shopping_list_id == world.list_ids[name]
    ]
    assert row.frozen is (state == "frozen")
    assert row.automatically_replannable is (state != "frozen")


@then(parsers.re(r'the list "(?P<name>[^"]+)" is frozen and still to buy'))
def the_list_is_frozen_and_to_buy(world: World, name: str) -> None:
    view = world.status(name)
    assert (view.frozen, view.status) == (True, "to_buy")


@then(
    parsers.re(
        rf'the purchase status of "(?P<name>[^"]+)" shows order (?P<order>\d+) recorded as paid R\$ (?P<paid>{AMOUNT}) '
        r'with tracking "(?P<tracking>[^"]+)"'
    )
)
def the_status_shows_a_recorded_order(world: World, name: str, order: str, paid: str, tracking: str) -> None:
    view = world.status(name).orders[int(order) - 1]
    assert (view.state, view.amount_paid, view.tracking) == ("recorded", _money(paid), tracking)


@then(parsers.re(r'the purchase status of "(?P<name>[^"]+)" shows order (?P<order>\d+) as not recorded'))
def the_status_shows_an_open_order(world: World, name: str, order: str) -> None:
    view = world.status(name).orders[int(order) - 1]
    assert (view.state, view.amount_paid) == ("not_recorded", None)


@then(parsers.re(r'the plan total is within the 2% target for "(?P<name>[^"]+)"'))
def the_plan_total_is_within_target(world: World, name: str) -> None:
    accuracy = world.status(name).accuracy
    assert accuracy.total_within_target is True
    assert (accuracy.planned, accuracy.paid) == (Money.of("4196.70"), Money.of("4230.00"))


@then(
    parsers.re(
        r'a monitoring run still collects the products of "(?P<name>[^"]+)" but no longer re-plans the whole list'
    )
)
def monitoring_collects_but_does_not_replan(world: World, name: str) -> None:
    mediator = world.mediator()
    products = {uuid.UUID(_product_of(item)) for item in ("Ryzen", "RAM", "SSD")}
    assert products <= set(PurchasingOpenPurchaseLists(_AsHandler(mediator)).product_ids())
    assert world.list_ids[name] not in _replannable_ids(mediator)


def _replannable_ids(mediator: Mediator) -> set[uuid.UUID]:
    saved = PlanningSavedLists(_AsHandler(mediator))
    return {item.shopping_list_id for item in ReplannableSavedLists(saved, _AsHandler(mediator)).saved_lists()}


@then(parsers.re(r'a monitoring run neither collects the products of "(?P<name>[^"]+)" nor re-plans it'))
def monitoring_ignores_the_list(world: World, name: str) -> None:
    mediator = world.mediator()
    products = {uuid.UUID(_product_of(item)) for item in ("Ryzen", "RAM", "SSD")}
    assert not products & set(PurchasingOpenPurchaseLists(_AsHandler(mediator)).product_ids())
    assert world.list_ids[name] not in _replannable_ids(mediator)


@then(parsers.re(r'plan v(?P<new>\d+) of "(?P<name>[^"]+)" keeps order 1 exactly as in plan v(?P<old>\d+)'))
def keeps_order_one(world: World, new: str, name: str, old: str) -> None:
    assert world.plan(name, int(new)).source_orders[0] == world.plan(name, int(old)).source_orders[0]
    assert world.plan(name, int(new)).buy_plan_id != world.plan(name, int(old)).buy_plan_id


@then(parsers.re(r'plan v(?P<new>\d+) of "(?P<name>[^"]+)" keeps orders 1 and 2 exactly as in plan v(?P<old>\d+)'))
def keeps_orders_one_and_two(world: World, new: str, name: str, old: str) -> None:
    assert world.plan(name, int(new)).source_orders[:2] == world.plan(name, int(old)).source_orders[:2]


@then(
    parsers.re(
        r'plan v(?P<version>\d+) of "(?P<name>[^"]+)" buys only the lines? '
        r"(?P<lines>\d+(?: and \d+)?) in its new orders"
    )
)
def buys_only_the_remaining_lines(world: World, version: str, name: str, lines: str) -> None:
    plan = world.plan(name, int(version))
    recorded = {"4": 2, "3": 1}[version]
    new_orders = plan.source_orders[recorded:]
    wanted = {int(number) for number in lines.split(" and ")}
    assert {item.line_number for order in new_orders for item in order.items} == wanted
    original = {row["line"]: int(row["units"]) for row in world.rows if row["item"] in {"Ryzen", "RAM", "SSD"}}
    for line in wanted:
        bought = sum(item.quantity.units for order in new_orders for item in order.items if item.line_number == line)
        assert bought == original[str(line)]
    assert all(item.line_number != 1 for order in new_orders for item in order.items)


@then(parsers.re(r'plan v2 of "(?P<name>[^"]+)" is unchanged'))
def plan_two_is_unchanged(world: World, name: str) -> None:
    assert world.plan(name, 2) == world.original_plans[(name, 2)]
    assert len(world.plan(name, 2).source_orders) == 3


@then(parsers.re(rf"(?P<code>[A-Z0-9]+) is verified from (?P<start>{MOMENT}) until (?P<end>{MOMENT})"))
def a_coupon_is_verified(world: World, code: str, start: str, end: str) -> None:
    view = world.coupon(code)
    assert (view.verified_at, view.verified_until) == (_moment(start), _moment(end))
    assert view.history[-1].kind == "verified"


@then(
    parsers.re(
        rf'the history of (?P<code>[A-Z0-9]+) ends with verified by "(?P<who>[^"]+)" on (?P<moment>{MOMENT}) '
        r"for the purchase"
    )
)
def the_history_notes_the_purchase(world: World, code: str, who: str, moment: str) -> None:
    assert world.record is not None
    last = world.coupon(code).history[-1]
    assert (last.kind, last.by, last.at, last.note) == (
        "verified",
        who,
        _moment(moment),
        f"purchase {world.record.purchase_id}",
    )


@then(parsers.re(r"the record reports (?P<code>[A-Z0-9]+) as (?P<outcome>[a-z_]+)"))
def the_record_reports_a_coupon(world: World, code: str, outcome: str) -> None:
    assert world.record is not None
    assert {result.code: result.outcome for result in world.record.coupon_results}[code] == outcome


@then(parsers.re(r'the list "(?P<name>[^"]+)" is not shown among the lists to buy'))
def the_list_is_not_shown(world: World, name: str) -> None:
    shown = _value_of(world.send(ListPurchaseLists()))
    assert world.list_ids[name] not in {view.shopping_list_id for view in shown}


@then(
    parsers.re(
        r'the dismissed lists show "(?P<name>[^"]+)" with the reason "(?P<reason>[^"]+)" '
        rf"and its deviation of R\$ (?P<amount>{AMOUNT})"
    )
)
def the_dismissed_list_keeps_its_figures(world: World, name: str, reason: str, amount: str) -> None:
    shown = _value_of(world.send(ListPurchaseLists(include_dismissed=True)))
    [view] = [view for view in shown if view.shopping_list_id == world.list_ids[name]]
    assert (view.status, view.dismissal_reason, view.deviation_amount) == ("dismissed", reason, _money(amount))


@then(parsers.re(r're-planning the remaining of "(?P<name>[^"]+)" is refused as (?P<kind>\w+)'))
def replanning_is_refused(world: World, name: str, kind: str) -> None:
    result = world.send(ReplanRemaining(world.list_ids[name]))
    assert type(_error_of(result)).__name__ == kind
    assert len(SqliteBuyPlanRepository(world.engine).list_for(ShoppingListId(world.list_ids[name]))) == 2


@then(
    parsers.re(
        rf'recording order (?P<order>\d+) of plan v(?P<version>\d+) of "(?P<name>[^"]+)" paid R\$ (?P<paid>{AMOUNT}) '
        r"is refused as (?P<kind>\w+)"
    )
)
def recording_is_refused(world: World, order: str, version: str, name: str, paid: str, kind: str) -> None:
    result = world.send(_record_command(world, name, order, version, paid, "", "victor"))
    assert type(_error_of(result)).__name__ == kind


@then(parsers.re(r'marking the list "(?P<name>[^"]+)" again is refused as (?P<kind>\w+)'))
def marking_is_refused(world: World, name: str, kind: str) -> None:
    result = world.send(MarkListToBuy(world.list_ids[name], "victor"))
    assert type(_error_of(result)).__name__ == kind


@then(parsers.re(r"the (?P<what>record|marking) is refused as (?P<kind>\w+)"))
def the_request_is_refused(world: World, what: str, kind: str) -> None:
    del what
    assert type(_error_of(world.outcome)).__name__ == kind


@then("the record is a replay of the stored purchase")
def the_record_is_a_replay(world: World) -> None:
    assert world.record is not None
    assert world.record.replayed is True


@then(parsers.re(r'"(?P<name>[^"]+)" has (?P<count>\d+) purchase'))
def the_list_has_purchases(world: World, name: str, count: str) -> None:
    stored = SqlitePurchaseRepository(world.engine).for_list(world.list_ids[name])
    assert len(stored) == int(count)


@then(
    parsers.re(
        rf'the purchase status of "(?P<name>[^"]+)" warns that the limit of (?P<limit>\d+) was already used '
        rf"on (?P<day>{DAY}) for order (?P<order>\d+)"
    )
)
def the_status_warns(world: World, name: str, limit: str, day: str, order: str) -> None:
    [warning] = world.status(name).orders[int(order) - 1].warnings
    assert (warning.kind, warning.limit, warning.latest_purchase_on) == (
        "per_cpf_limit_already_used",
        int(limit),
        _day(day),
    )
    assert warning.offer_id == world.limited_offer_id


@then(parsers.re(r'the purchase status of "(?P<name>[^"]+)" does not warn for order (?P<order>\d+)'))
def the_status_does_not_warn(world: World, name: str, order: str) -> None:
    assert world.status(name).orders[int(order) - 1].warnings == ()


@then(
    parsers.re(
        rf'the purchase status of "(?P<name>[^"]+)" shows order (?P<order>\d+) arrived on (?P<day>{DAY}) '
        r"after (?P<days>\d+) business days"
    )
)
def the_status_shows_the_arrival(world: World, name: str, order: str, day: str, days: str) -> None:
    view = world.status(name).orders[int(order) - 1]
    assert (view.arrived_on, view.arrival_business_days) == (_day(day), int(days))


@then(
    parsers.re(r'recording the arrival of order (?P<order>\d+) of "(?P<name>[^"]+)" again is refused as (?P<kind>\w+)')
)
def arriving_again_is_refused(world: World, order: str, name: str, kind: str) -> None:
    purchase_id = world.status(name).orders[int(order) - 1].purchase_id
    assert purchase_id is not None
    result = world.send(RecordArrival(purchase_id, date(2026, 12, 24), "ana"))
    assert type(_error_of(result)).__name__ == kind


@then(parsers.re(rf"the adjusted Kabum estimate is a fee of R\$ (?P<fee>{AMOUNT}) and (?P<days>\d+) shipping days"))
def the_adjusted_estimate(world: World, fee: str, days: str) -> None:
    assert world.estimate is not None
    adjusted = build_recorded_shipping_estimates(world.engine).adjusted({"Kabum": world.estimate})
    assert adjusted["Kabum"].fee == _money(fee)
    assert adjusted["Kabum"].shipping_business_days == int(days)
    assert adjusted["Kabum"].handling_business_days == 2


@then(
    parsers.re(
        rf"a plan made afterwards charges Kabum R\$ (?P<fee>{AMOUNT}) for shipping and still marks it as an estimate"
    )
)
def a_later_plan_uses_the_estimate(world: World, fee: str) -> None:
    assert world.estimate is not None
    catalog = build_collected_offer_catalog(
        world.engine,
        [Source(SourceId("kabum"), "Kabum")],
        [],
        [world.estimate],
        estimate_adjuster=build_recorded_shipping_estimates(world.engine),
    )
    [rule] = catalog.shipping_rules_for(frozenset({OrderGroup("Kabum")}))
    assert (rule.fee, rule.basis) == (_money(fee), ShippingBasis.ESTIMATE)


@then(parsers.re(r're-planning the whole list "(?P<name>[^"]+)" is refused as (?P<kind>\w+)'))
def replanning_the_whole_list_is_refused(world: World, name: str, kind: str) -> None:
    result = world.send(ReplanShoppingList(world.list_ids[name]))
    assert type(_error_of(result)).__name__ == kind
    assert len(SqliteBuyPlanRepository(world.engine).list_for(ShoppingListId(world.list_ids[name]))) == 2
