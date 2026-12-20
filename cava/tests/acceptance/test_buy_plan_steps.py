import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.application.commands.create_buy_plan import BuyPlanCreated
from cava.core.planning.application.queries.get_plan import BuyPlanView, GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.infrastructure.fixture.planning_fixture import load_planning_fixture
from cava.core.planning.infrastructure.in_memory import InMemoryOfferCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money, format_brl
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios("buy_plan.feature")

type FixtureDocument = dict[str, Any]

PLANNING_INSTANT = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
OFFERS_SEEN_AT = "2026-12-20T10:00:00-03:00"


@dataclass(frozen=True, slots=True)
class PlannedFixture:
    created: BuyPlanCreated
    view: BuyPlanView
    database_file: Path


@pytest.fixture
def fixture_document() -> FixtureDocument:
    return {"shopping_list": {"name": "Lista de aceitação", "lines": []}, "order_groups": [], "offers": []}


@given(parsers.parse('line "{label}" qty {quantity:d}'))
def line_with_quantity(fixture_document: FixtureDocument, label: str, quantity: int) -> None:
    _add_line(fixture_document, label, quantity)


@given(parsers.parse('{source} offers it at R$ {price} with "limite de {limit:d} por CPF", shipping R$ {fee}'))
def offer_with_per_customer_limit(
    fixture_document: FixtureDocument, source: str, price: str, limit: int, fee: str
) -> None:
    _add_order_group(fixture_document, source, fee)
    _add_offer(fixture_document, source, _last_line_product(fixture_document), price, per_customer_limit=limit)


@given(parsers.parse("{source} offers it at R$ {price} with stock {stock:d}, shipping R$ {fee}"))
def offer_with_stock(fixture_document: FixtureDocument, source: str, price: str, stock: int, fee: str) -> None:
    _add_order_group(fixture_document, source, fee)
    _add_offer(fixture_document, source, _last_line_product(fixture_document), price, stock=stock)


@given(parsers.parse("two lines both cheapest at Kabum with shipping R$ {fee}"))
def two_lines_cheapest_at_kabum(fixture_document: FixtureDocument, fee: str) -> None:
    _add_order_group(fixture_document, "Kabum", fee)
    _add_order_group(fixture_document, "Pichau", "25.00")
    for label, kabum_price, pichau_price in (("SSD 1TB", "280.00", "290.00"), ("Cabo SATA", "30.00", "35.00")):
        product = _add_line(fixture_document, label, 1)
        _add_offer(fixture_document, "Kabum", product, kabum_price, stock=10)
        _add_offer(fixture_document, "Pichau", product, pichau_price, stock=10)


@when("fixture.json is planned with CreateBuyPlan", target_fixture="planned")
def plan_the_fixture(fixture_document: FixtureDocument, tmp_path: Path) -> PlannedFixture:
    return _plan(fixture_document, tmp_path)


@when("a plan is created", target_fixture="planned")
def create_a_plan(fixture_document: FixtureDocument, tmp_path: Path) -> PlannedFixture:
    line_with_quantity(fixture_document, "Ryzen 5 7600", 3)
    offer_with_per_customer_limit(fixture_document, "Kabum", "1,049.00", 2, "0.00")
    offer_with_stock(fixture_document, "Pichau", "1,079.00", 10, "0.00")
    return _plan(fixture_document, tmp_path)


@then(
    parsers.parse(
        "{first_units:d} units come from {first_source} and {second_units:d} from {second_source}, "
        "and the total is R$ {total}"
    )
)
def units_split_between_sources(
    planned: PlannedFixture, first_units: int, first_source: str, second_units: int, second_source: str, total: str
) -> None:
    assert _units_from(planned.view, first_source) == first_units
    assert _units_from(planned.view, second_source) == second_units
    assert planned.view.pay_now == _money(total)
    assert format_brl(planned.view.pay_now) == "R$ " + _pt_br_digits(total)


@then(parsers.parse("the plan has one {source} order with shipping R$ {shipping}"))
def one_order_with_shipping_once(fixture_document: FixtureDocument, tmp_path: Path, source: str, shipping: str) -> None:
    view = _plan(fixture_document, tmp_path).view

    assert [order.display_name for order in view.source_orders] == [source]
    order = view.source_orders[0]
    assert order.shipping == _money(shipping)
    assert [item.product_id for item in order.items] == ["ssd-1tb", "cabo-sata"]
    assert view.pay_now == Money.of("335.00")


@then("the ListPlans query returns it with its total and creation time")
def list_plans_returns_the_plan(planned: PlannedFixture) -> None:
    # A fresh engine and mediator prove the plan was read back from the database file, not from memory.
    engine = create_database_engine(planned.database_file)
    try:
        mediator = build_mediator(
            engine=engine, clock=FakeClock(PLANNING_INSTANT), offer_catalog=InMemoryOfferCatalog((), ())
        )
        summaries = _value_of(mediator.send(ListPlans()))
    finally:
        engine.dispose()

    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.buy_plan_id == planned.created.buy_plan_id
    assert summary.pay_now == Money.of("3177.00")
    assert summary.created_at == PLANNING_INSTANT


def _plan(fixture_document: FixtureDocument, tmp_path: Path) -> PlannedFixture:
    fixture_file = tmp_path / "fixture.json"
    fixture_file.write_text(json.dumps(fixture_document), encoding="utf-8")
    fixture = _value_of(load_planning_fixture(fixture_file))
    database_file = tmp_path / "cava.db"
    engine = create_database_engine(database_file)
    try:
        upgrade_database(engine)
        mediator = build_mediator(engine=engine, clock=FakeClock(PLANNING_INSTANT), offer_catalog=fixture.offer_catalog)
        created = _value_of(mediator.send(fixture.create_buy_plan))
        view = _value_of(mediator.send(GetPlan(created.buy_plan_id)))
    finally:
        engine.dispose()
    return PlannedFixture(created, view, database_file)


def _add_line(fixture_document: FixtureDocument, label: str, quantity: int) -> str:
    product = label.lower().replace(" ", "-")
    fixture_document["shopping_list"]["lines"].append(
        {"label": label, "quantity": quantity, "accepted_products": [product]}
    )
    return product


def _last_line_product(fixture_document: FixtureDocument) -> str:
    product: str = fixture_document["shopping_list"]["lines"][-1]["accepted_products"][0]
    return product


def _add_order_group(fixture_document: FixtureDocument, source: str, fee: str) -> None:
    if all(group["source"] != source for group in fixture_document["order_groups"]):
        fixture_document["order_groups"].append({"source": source, "shipping_fee": str(_money(fee).amount)})


def _add_offer(
    fixture_document: FixtureDocument,
    source: str,
    product: str,
    price: str,
    *,
    stock: int | None = None,
    per_customer_limit: int | None = None,
) -> None:
    fixture_document["offers"].append(
        {
            "id": f"{source.lower()}-{product}",
            "product": product,
            "source": source,
            "unit_prices": {"card": str(_money(price).amount)},
            "stock": stock,
            "per_customer_limit": per_customer_limit,
            "seen_at": OFFERS_SEEN_AT,
        }
    )


def _units_from(view: BuyPlanView, source: str) -> int:
    return sum(item.quantity for order in view.source_orders if order.source == source for item in order.items)


def _money(us_formatted_amount: str) -> Money:
    """The Gherkin writes amounts in US format ("1,049.00")."""
    return Money.of(us_formatted_amount.replace(",", ""))


def _pt_br_digits(us_formatted_amount: str) -> str:
    return us_formatted_amount.translate(str.maketrans(",.", ".,"))


def _value_of[T](result: Result[T, Any]) -> T:
    match result:
        case Ok(value):
            return value
        case Err(error):
            raise AssertionError(f"expected Ok, got {error}")
