import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import highspy
import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.app.composition_root import build_mediator
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.planning.application.commands.create_buy_plan import BuyPlanCreated
from cava.core.planning.application.queries.get_plan import AppliedCouponView, BuyPlanView, ExtraItemView, GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.infrastructure.fixture.planning_fixture import load_planning_fixture
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money, format_brl
from cava.core.shared_kernel.result import Err, Ok, Result

scenarios(
    "buy_plan.feature",
    "payment_methods.feature",
    "coupons.feature",
    "free_shipping.feature",
    "free_shipping_coupons.feature",
    "cashback.feature",
    "extras.feature",
    "condition_and_staleness.feature",
    "deadline.feature",
    "plan_quality.feature",
)

type FixtureDocument = dict[str, Any]

CODE = r"(?P<code>[A-Z0-9]+)"
AMOUNT = r"[\d,.]+"
DAY = r"\d{2}/\d{2}/\d{4}"
MOMENT = r"\d{2}/\d{2}/\d{4} \d{2}:\d{2}"

DEFAULT_PORTAL = "Méliuz"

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


@pytest.fixture
def planning_instant() -> datetime:
    return PLANNING_INSTANT


@given(parsers.re(r'line "(?P<label>[^"]+)" qty (?P<quantity>\d+)'), converters={"quantity": int})
def line_with_quantity(fixture_document: FixtureDocument, label: str, quantity: int) -> None:
    _add_line(fixture_document, label, quantity)


@given(
    parsers.re(
        r'line "(?P<first_label>[^"]+)" qty (?P<first_quantity>\d+) '
        r'and line "(?P<second_label>[^"]+)" qty (?P<second_quantity>\d+)'
    ),
    converters={"first_quantity": int, "second_quantity": int},
)
def two_lines_with_quantities(
    fixture_document: FixtureDocument, first_label: str, first_quantity: int, second_label: str, second_quantity: int
) -> None:
    _add_line(fixture_document, first_label, first_quantity)
    _add_line(fixture_document, second_label, second_quantity)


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


@given(
    parsers.re(
        rf"(?P<source>\w+) sells (?P<first>\w+) R\$ (?P<first_price>{AMOUNT}) "
        rf"and (?P<second>\w+) R\$ (?P<second_price>{AMOUNT}), "
        rf"shipping R\$ (?P<fee>{AMOUNT}), free from R\$ (?P<threshold>{AMOUNT})"
    )
)
def sells_two_items_with_free_shipping_threshold(
    fixture_document: FixtureDocument,
    source: str,
    first: str,
    first_price: str,
    second: str,
    second_price: str,
    fee: str,
    threshold: str,
) -> None:
    _add_order_group(fixture_document, source, fee, free_shipping_threshold=threshold)
    for short_name, price in ((first, first_price), (second, second_price)):
        _add_offer(fixture_document, source, _product_of_line_starting_with(fixture_document, short_name), price)


@given(parsers.parse('{source} sells "{label}" at R$ {pix_price} PIX / R$ {card_price} card'))
def sells_with_pix_and_card_prices(
    fixture_document: FixtureDocument, source: str, label: str, pix_price: str, card_price: str
) -> None:
    _add_offer(
        fixture_document, source, _product_of(label), card_price, unit_prices={"pix": pix_price, "card": card_price}
    )


@given(parsers.parse('{source} sells "{label}" card-only at R$ {price}'))
def sells_card_only(fixture_document: FixtureDocument, source: str, label: str, price: str) -> None:
    _add_offer(fixture_document, source, _product_of(label), price)


@given(parsers.parse('{source} sells "{label}" PIX-only at R$ {price}'))
def sells_pix_only(fixture_document: FixtureDocument, source: str, label: str, price: str) -> None:
    _add_offer(fixture_document, source, _product_of(label), price, unit_prices={"pix": price})


@given(parsers.parse("{source} has free shipping"))
def free_shipping(fixture_document: FixtureDocument, source: str) -> None:
    _add_order_group(fixture_document, source, "0.00")


@given(parsers.parse("{source} shipping is R$ {fee}, free from R$ {threshold}"))
def shipping_with_free_threshold(fixture_document: FixtureDocument, source: str, fee: str, threshold: str) -> None:
    _add_order_group(fixture_document, source, fee, free_shipping_threshold=threshold)


@given(parsers.parse('{source} rule "PIX {percent}%"'))
def source_pix_rule(fixture_document: FixtureDocument, source: str, percent: str) -> None:
    fixture_document.setdefault("pix_rules", []).append({"source": source, "discount_percent": percent})


@given(parsers.parse("a {source} listing card {card_price} showing PIX {pix_price}"))
def listing_with_its_own_pix_price(
    fixture_document: FixtureDocument, source: str, card_price: str, pix_price: str
) -> None:
    _add_listing(fixture_document, source, card_price, unit_prices={"card": card_price, "pix": pix_price})


@given(parsers.re(r"a (?P<source>\w+) listing card-only (?P<price>[\d,.]+)"))
def card_only_listing(fixture_document: FixtureDocument, source: str, price: str) -> None:
    _add_listing(fixture_document, source, price)


@given(parsers.re(r"a (?P<source>\w+) listing card-only (?P<price>[\d,.]+) and no (?P<rule_source>\w+) PIX rule"))
def card_only_listing_without_a_source_rule(
    fixture_document: FixtureDocument, source: str, price: str, rule_source: str
) -> None:
    assert all(rule["source"] != rule_source for rule in fixture_document.get("pix_rules", []))
    _add_listing(fixture_document, source, price)


@given(parsers.re(r"a (?P<source>\w+) order subtotal R\$ (?P<amount>[\d,.]+) PIX"))
def order_with_pix_subtotal(fixture_document: FixtureDocument, source: str, amount: str) -> None:
    product = _add_line(fixture_document, f"Pedido {source}", 1)
    _add_order_group(fixture_document, source, "0.00")
    _add_offer(fixture_document, source, product, amount, unit_prices={"pix": amount})


@given(
    parsers.re(
        rf"a (?P<source>\w+) order subtotal R\$ (?P<amount>{AMOUNT}) PIX, "
        rf"coupon R\$ (?P<coupon>{AMOUNT}), free shipping"
    )
)
def order_with_pix_subtotal_and_coupon(
    fixture_document: FixtureDocument, source: str, amount: str, coupon: str
) -> None:
    order_with_pix_subtotal(fixture_document, source, amount)
    _add_coupon(fixture_document, "CUPOM100", {"amount": _fixture_money(coupon)})


@given(
    parsers.re(
        r'a (?P<source>\w+) order with "(?P<first_label>[^"]+)" at R\$ (?P<first_price>[\d,.]+) PIX '
        r'and "(?P<second_label>[^"]+)" at R\$ (?P<second_price>[\d,.]+) PIX'
    )
)
def order_with_two_pix_items(
    fixture_document: FixtureDocument,
    source: str,
    first_label: str,
    first_price: str,
    second_label: str,
    second_price: str,
) -> None:
    _add_order_group(fixture_document, source, "0.00")
    for label, price in ((first_label, first_price), (second_label, second_price)):
        product = _add_line(fixture_document, label, 1)
        _add_offer(fixture_document, source, product, price, unit_prices={"pix": price})


@given(
    parsers.re(
        r'(?P<source>[\w ]+?) seller "(?P<seller>[^"]+)" offers "(?P<label>[^"]+)" '
        r"by PIX at R\$ (?P<price>[\d,.]+), free shipping"
    )
)
def seller_offers_by_pix_with_free_shipping(
    fixture_document: FixtureDocument, source: str, seller: str, label: str, price: str
) -> None:
    _add_order_group(fixture_document, source, "0.00", seller=seller)
    _add_offer(fixture_document, source, _product_of(label), price, unit_prices={"pix": price}, seller=seller)


@given(parsers.re(r"(?P<source>\w+) coupons apply to the card price"))
def coupons_apply_to_the_card_price(fixture_document: FixtureDocument, source: str) -> None:
    fixture_document.setdefault("coupon_price_bases", []).append({"source": source, "base": "card_price"})


@given(parsers.re(rf"verified {CODE} (?P<percent>[\d.]+)%, min R\$ (?P<minimum>[\d,.]+), cap R\$ (?P<cap>[\d,.]+)"))
def percent_coupon_with_minimum_and_cap(
    fixture_document: FixtureDocument, code: str, percent: str, minimum: str, cap: str
) -> None:
    _add_coupon(
        fixture_document,
        code,
        {"percent": percent, "cap": _fixture_money(cap)},
        minimum={"amount": _fixture_money(minimum), "base": "eligible_items"},
    )


@given(parsers.re(rf"verified {CODE} (?P<percent>[\d.]+)%, cap R\$ (?P<cap>[\d,.]+), non-stackable"))
def non_stackable_percent_coupon_with_cap(fixture_document: FixtureDocument, code: str, percent: str, cap: str) -> None:
    _add_coupon(fixture_document, code, {"percent": percent, "cap": _fixture_money(cap)}, stackable=False)


@given(parsers.re(rf"verified {CODE} R\$ (?P<amount>[\d,.]+), min R\$ (?P<minimum>[\d,.]+), non-stackable"))
def non_stackable_fixed_coupon_with_minimum(
    fixture_document: FixtureDocument, code: str, amount: str, minimum: str
) -> None:
    _add_coupon(
        fixture_document,
        code,
        {"amount": _fixture_money(amount)},
        minimum={"amount": _fixture_money(minimum), "base": "eligible_items"},
        stackable=False,
    )


@given(
    parsers.re(
        rf"verified {CODE} R\$ (?P<amount>[\d,.]+), "
        r"expires (?P<day>\d{1,2}) Dec (?P<year>\d{4}) (?P<hour>\d{2}):(?P<minute>\d{2})"
    )
)
def fixed_coupon_with_expiry(
    fixture_document: FixtureDocument, code: str, amount: str, day: str, year: str, hour: str, minute: str
) -> None:
    expires_at = datetime(int(year), 12, int(day), int(hour), int(minute), tzinfo=BUSINESS_TIME_ZONE)
    _add_coupon(fixture_document, code, {"amount": _fixture_money(amount)}, expires_at=expires_at.isoformat())


@given(parsers.re(rf'verified {CODE} R\$ (?P<amount>[\d,.]+) on "(?P<label>[^"]+)" only'))
def fixed_coupon_on_one_product(fixture_document: FixtureDocument, code: str, amount: str, label: str) -> None:
    _add_coupon(fixture_document, code, {"amount": _fixture_money(amount)}, eligible_products=[_product_of(label)])


@given(parsers.re(rf"verified {CODE} (?P<percent>[\d.]+)%, no minimum, no cap"))
def uncapped_percent_coupon_without_minimum(fixture_document: FixtureDocument, code: str, percent: str) -> None:
    _add_coupon(fixture_document, code, {"percent": percent})


@given(parsers.re(rf"single-use {CODE} R\$ (?P<amount>[\d,.]+) for every (?P<source>[\w ]+?) seller"))
def single_use_coupon_at_every_seller(fixture_document: FixtureDocument, code: str, amount: str, source: str) -> None:
    sellers = [
        group["seller"]
        for group in fixture_document["order_groups"]
        if group["source"] == source and group.get("seller") is not None
    ]
    assert sellers, f"no {source} seller in the fixture"
    for seller in sellers:
        fixture_document.setdefault("coupons", []).append(
            {
                "code": code,
                "source": source,
                "seller": seller,
                "discount": {"amount": _fixture_money(amount)},
                "multi_use": False,
                "verification": "verified",
            }
        )


@given(
    parsers.re(
        rf"a (?P<source>\w+) order subtotal R\$ (?P<amount>{AMOUNT}), shipping R\$ (?P<fee>{AMOUNT}), no threshold"
    )
)
def card_order_with_shipping_and_no_threshold(
    fixture_document: FixtureDocument, source: str, amount: str, fee: str
) -> None:
    product = _add_line(fixture_document, f"Pedido {source}", 1)
    _add_order_group(fixture_document, source, fee)
    _add_offer(fixture_document, source, product, amount)


@given(
    parsers.re(
        rf"(?P<free_code>[A-Z0-9]+) stackable free shipping min R\$ (?P<minimum>{AMOUNT}) "
        rf"and {CODE} (?P<percent>[\d.]+)% non-stackable cap R\$ (?P<cap>{AMOUNT})"
    )
)
def stackable_free_shipping_and_non_stackable_percent_coupons(
    fixture_document: FixtureDocument, free_code: str, minimum: str, code: str, percent: str, cap: str
) -> None:
    _add_coupon(
        fixture_document,
        free_code,
        {"free_shipping": True},
        minimum={"amount": _fixture_money(minimum), "base": "whole_order"},
        stackable=True,
    )
    _add_coupon(fixture_document, code, {"percent": percent, "cap": _fixture_money(cap)}, stackable=False)


@given(parsers.re(rf"(?P<verification>verified|unverified) {CODE} free shipping min R\$ (?P<minimum>{AMOUNT})"))
def free_shipping_coupon_with_minimum(
    fixture_document: FixtureDocument, verification: str, code: str, minimum: str
) -> None:
    _add_coupon(
        fixture_document,
        code,
        {"free_shipping": True},
        minimum={"amount": _fixture_money(minimum), "base": "whole_order"},
        verification=verification,
    )


@given(parsers.re(rf"(?P<verification>verified|unverified) {CODE} worth R\$ (?P<amount>{AMOUNT})"))
def fixed_coupon_with_verification(
    fixture_document: FixtureDocument, verification: str, code: str, amount: str
) -> None:
    _add_coupon(fixture_document, code, {"amount": _fixture_money(amount)}, verification=verification)


@given(parsers.re(rf"(?P<verification>verified|unverified) {CODE} worth R\$ (?P<amount>{AMOUNT}) from a promo page"))
def fixed_coupon_from_a_promo_page(
    fixture_document: FixtureDocument, verification: str, code: str, amount: str
) -> None:
    _add_coupon(fixture_document, code, {"amount": _fixture_money(amount)}, verification=verification)


@given(
    parsers.re(
        rf"(?P<verification>verified|unverified) {CODE} worth R\$ (?P<amount>{AMOUNT}) from the (?P<provider>.+) portal"
    )
)
def fixed_coupon_from_a_cashback_portal(
    fixture_document: FixtureDocument, verification: str, code: str, amount: str, provider: str
) -> None:
    _add_coupon(
        fixture_document,
        code,
        {"amount": _fixture_money(amount)},
        verification=verification,
        cashback_provider=provider,
    )


@given(parsers.re(rf"verified {CODE} worth R\$ (?P<amount>{AMOUNT}) limited to an unknown category"))
def verified_fixed_coupon_with_unknown_eligibility(fixture_document: FixtureDocument, code: str, amount: str) -> None:
    _add_coupon(fixture_document, code, {"amount": _fixture_money(amount)}, eligibility_known=False)


@given(parsers.re(rf"{CODE} is marked failed"))
def coupon_marked_failed(fixture_document: FixtureDocument, code: str) -> None:
    [coupon] = [coupon for coupon in fixture_document.get("coupons", []) if coupon["code"] == code]
    coupon["verification"] = "failed"


@given(
    parsers.re(
        rf"(?P<source>\w+) cashback (?P<percent>[\d.]+)% cap R\$ (?P<cap>{AMOUNT}) min R\$ (?P<minimum>{AMOUNT})"
    )
)
def portal_cashback_with_cap_and_minimum(
    fixture_document: FixtureDocument, source: str, percent: str, cap: str, minimum: str
) -> None:
    _add_cashback_rule(fixture_document, source, DEFAULT_PORTAL, "portal", percent, cap=cap, minimum=minimum)


@given(parsers.re(r'(?P<source>[\w ]+?) portal "(?P<provider>[^"]+)" cashback (?P<percent>[\d.]+)%'))
def portal_cashback(fixture_document: FixtureDocument, source: str, provider: str, percent: str) -> None:
    _add_cashback_rule(fixture_document, source, provider, "portal", percent)


@given(parsers.re(r"(?P<source>[\w ]+?) own cashback program (?P<percent>[\d.]+)%"))
def own_cashback_program(fixture_document: FixtureDocument, source: str, percent: str) -> None:
    _add_cashback_rule(fixture_document, source, source, "source_program", percent)


@given(parsers.re(r"the (?P<source>[\w ]+?) cashback provider is disabled"))
def cashback_provider_disabled(fixture_document: FixtureDocument, source: str) -> None:
    providers = [rule["provider"] for rule in fixture_document.get("cashback_rules", []) if rule["source"] == source]
    assert providers, f"no {source} cashback rule in the fixture"
    fixture_document.setdefault("cashback_providers", []).extend(
        {"provider": provider, "enabled": False} for provider in providers
    )


@given(parsers.re(r'portal rule "void with third-party coupons"'))
def portal_rule_voided_by_outside_coupons(fixture_document: FixtureDocument) -> None:
    rule = fixture_document["cashback_rules"][-1]
    assert rule["kind"] == "portal"
    rule["void_with_outside_coupons"] = True


@given(
    parsers.re(
        rf'line "(?P<label>[^"]+)" qty (?P<quantity>\d+) at (?P<source>\w+) R\$ (?P<price>{AMOUNT}), '
        rf"shipping R\$ (?P<fee>{AMOUNT}), free from R\$ (?P<threshold>{AMOUNT})"
    )
)
def line_sold_at_a_source_with_a_threshold(
    fixture_document: FixtureDocument, label: str, quantity: str, source: str, price: str, fee: str, threshold: str
) -> None:
    product = _add_line(fixture_document, label, int(quantity))
    _add_order_group(fixture_document, source, fee, free_shipping_threshold=threshold)
    _add_offer(fixture_document, source, product, price)


@given(
    parsers.re(
        rf'line "(?P<label>[^"]+)" qty (?P<quantity>\d+) at (?P<source>\w+) R\$ (?P<price>{AMOUNT}), free shipping'
    )
)
def line_sold_at_a_source_with_free_shipping(
    fixture_document: FixtureDocument, label: str, quantity: str, source: str, price: str
) -> None:
    product = _add_line(fixture_document, label, int(quantity))
    _add_order_group(fixture_document, source, "0.00")
    _add_offer(fixture_document, source, product, price)


@given(parsers.re(rf'useful extra "(?P<label>[^"]+)" at (?P<source>\w+) R\$ (?P<price>{AMOUNT})'))
def useful_extra_at_a_source(fixture_document: FixtureDocument, label: str, source: str, price: str) -> None:
    product = _product_of(label)
    fixture_document["shopping_list"].setdefault("useful_extras", []).append(
        {"label": label, "accepted_products": [product]}
    )
    _add_offer(fixture_document, source, product, price)


@given(parsers.re(r'line "(?P<label>[^"]+)" has an extra-units cap of (?P<cap>\d+)'))
def line_with_an_extra_units_cap(fixture_document: FixtureDocument, label: str, cap: str) -> None:
    _line_labelled(fixture_document, label)["extra_units_cap"] = int(cap)


@given(parsers.re(r'line "(?P<label>[^"]+)" has refs "(?P<refs>[^"]+)"'))
def line_with_refs(fixture_document: FixtureDocument, label: str, refs: str) -> None:
    _line_labelled(fixture_document, label)["refs"] = refs.split(", ")


@given(
    parsers.re(
        rf"(?P<verification>verified|unverified) {CODE} worth R\$ (?P<amount>{AMOUNT}), "
        rf"min R\$ (?P<minimum>{AMOUNT})"
    )
)
def fixed_coupon_with_verification_and_minimum(
    fixture_document: FixtureDocument, verification: str, code: str, amount: str, minimum: str
) -> None:
    _add_coupon(
        fixture_document,
        code,
        {"amount": _fixture_money(amount)},
        minimum={"amount": _fixture_money(minimum), "base": "whole_order"},
        verification=verification,
    )


@given(parsers.re(rf"now is (?P<moment>{MOMENT})"), target_fixture="planning_instant")
def now_is(moment: str) -> datetime:
    return _moment(moment)


@given(parsers.re(r'line "(?P<label>[^"]+)" allows used offers'))
def line_allows_used_offers(fixture_document: FixtureDocument, label: str) -> None:
    _line_labelled(fixture_document, label)["used_allowed"] = True


@given(parsers.re(r"(?P<source>\w+) is a Failing source"))
def failing_source(fixture_document: FixtureDocument, source: str) -> None:
    fixture_document.setdefault("failing_sources", []).append(source)


@given(
    parsers.re(
        r'(?P<source>\w+) offers "(?P<label>[^"]+)" (?P<condition>new|used|refurbished|unknown) '
        rf"at R\$ (?P<price>{AMOUNT}), shipping R\$ (?P<fee>{AMOUNT})"
    )
)
def offer_with_condition(
    fixture_document: FixtureDocument, source: str, label: str, condition: str, price: str, fee: str
) -> None:
    _add_order_group(fixture_document, source, fee)
    _add_offer(fixture_document, source, _product_of(label), price, condition=condition)


@given(
    parsers.re(
        rf'(?P<source>\w+) offers "(?P<label>[^"]+)" at R\$ (?P<price>{AMOUNT}) with free shipping, '
        rf"seen (?P<moment>{MOMENT})"
    )
)
def offer_seen_at(fixture_document: FixtureDocument, source: str, label: str, price: str, moment: str) -> None:
    _add_order_group(fixture_document, source, "0.00")
    _add_offer(fixture_document, source, _product_of(label), price, seen_at=_moment(moment).isoformat())


@given(parsers.re(rf"the deadline is (?P<day>{DAY})"))
def deadline_is(fixture_document: FixtureDocument, day: str) -> None:
    fixture_document["shopping_list"]["deadline"] = _day(day).isoformat()


@given(
    parsers.re(
        rf'(?P<source>\w+) offers "(?P<label>[^"]+)" at R\$ (?P<price>{AMOUNT}) with free shipping, '
        rf"arriving (?P<day>{DAY})"
    )
)
def offer_arriving_on(fixture_document: FixtureDocument, source: str, label: str, price: str, day: str) -> None:
    _add_order_group(fixture_document, source, "0.00")
    _add_offer(fixture_document, source, _product_of(label), price, expected_arrival=_day(day).isoformat())


@given(
    parsers.re(
        rf'(?P<source>\w+) offers "(?P<label>[^"]+)" at R\$ (?P<price>{AMOUNT}) with free shipping, '
        rf"stock (?P<stock>\d+), arriving (?P<day>{DAY})"
    )
)
def offer_with_stock_arriving_on(
    fixture_document: FixtureDocument, source: str, label: str, price: str, stock: str, day: str
) -> None:
    offer_arriving_on(fixture_document, source, label, price, day)
    fixture_document["offers"][-1]["stock"] = int(stock)


@given("50 lines with 500 offers")
def fifty_lines_with_five_hundred_offers(fixture_document: FixtureDocument) -> None:
    for number in range(1, 51):
        product = _add_line(fixture_document, f"Item {number}", 1)
        for source_number in range(10):
            source = f"Fonte{source_number}"
            _add_order_group(fixture_document, source, "20.00", free_shipping_threshold="900.00")
            price = 50 + number + (number * 7 + source_number * 13) % 40
            _add_offer(fixture_document, source, product, f"{price}.00")


@given("the solver reaches its time limit")
def solver_reaches_its_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    class HighsAtItsTimeLimit(highspy.Highs):
        """Solves as usual but reports that the time limit ended the search, so no machine has to be slow."""

        def getModelStatus(self) -> highspy.HighsModelStatus:  # noqa: N802  # highspy's name
            return highspy.HighsModelStatus.kTimeLimit

    monkeypatch.setattr(highspy, "Highs", HighsAtItsTimeLimit)


@when("fixture.json is planned with CreateBuyPlan", target_fixture="planned")
def plan_the_fixture(fixture_document: FixtureDocument, tmp_path: Path, planning_instant: datetime) -> PlannedFixture:
    return _plan(fixture_document, tmp_path, planning_instant)


@when("I create a buy plan", target_fixture="planned")
def create_a_buy_plan(fixture_document: FixtureDocument, tmp_path: Path, planning_instant: datetime) -> PlannedFixture:
    return _plan(fixture_document, tmp_path, planning_instant)


@when("I include stale offers", target_fixture="planned")
def include_stale_offers(
    fixture_document: FixtureDocument, tmp_path: Path, planning_instant: datetime
) -> PlannedFixture:
    return _plan(fixture_document | {"include_stale": True}, tmp_path, planning_instant)


@when(
    parsers.re(r"fixture.json is planned with CreateBuyPlan on (?P<day>\d{1,2}) Dec (?P<year>\d{4})"),
    target_fixture="planned",
)
def plan_the_fixture_on(
    fixture_document: FixtureDocument, tmp_path: Path, planning_instant: datetime, day: str, year: str
) -> PlannedFixture:
    assert planning_instant.date() == date(int(year), 12, int(day))
    return _plan(fixture_document, tmp_path, planning_instant)


@when("a plan is created", target_fixture="planned")
def create_a_plan(fixture_document: FixtureDocument, tmp_path: Path, planning_instant: datetime) -> PlannedFixture:
    line_with_quantity(fixture_document, "Ryzen 5 7600", 3)
    offer_with_per_customer_limit(fixture_document, "Kabum", "1,049.00", 2, "0.00")
    offer_with_stock(fixture_document, "Pichau", "1,079.00", 10, "0.00")
    return _plan(fixture_document, tmp_path, planning_instant)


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
def one_order_with_shipping_once(
    fixture_document: FixtureDocument, tmp_path: Path, planning_instant: datetime, source: str, shipping: str
) -> None:
    view = _plan(fixture_document, tmp_path, planning_instant).view

    assert [order.display_name for order in view.source_orders] == [source]
    order = view.source_orders[0]
    assert order.shipping == _money(shipping)
    assert [item.product_id for item in order.items] == ["ssd-1tb", "cabo-sata"]
    assert view.pay_now == Money.of("335.00")


@then(
    parsers.re(
        rf"the plan has (?P<count>\d+) (?P<source>\w+) orders? with both items, "
        rf"shipping R\$ (?P<shipping>{AMOUNT}), total R\$ (?P<total>{AMOUNT})"
    ),
    converters={"count": int},
)
def plan_with_every_item_in_one_order(
    planned: PlannedFixture, fixture_document: FixtureDocument, count: int, source: str, shipping: str, total: str
) -> None:
    orders = planned.view.source_orders
    assert len(orders) == count
    assert all(order.source == source for order in orders)
    [order] = orders
    line_products = [line["accepted_products"][0] for line in fixture_document["shopping_list"]["lines"]]
    assert [item.product_id for item in order.items] == line_products
    assert (order.shipping, order.total) == (_money(shipping), _money(total))
    assert planned.view.pay_now == _money(total)


@then(parsers.re(rf"the (?P<source>[\w ]+?) order has shipping R\$ (?P<shipping>{AMOUNT})"))
def order_shipping(planned: PlannedFixture, source: str, shipping: str) -> None:
    [order] = [order for order in planned.view.source_orders if order.source == source]
    assert order.shipping == _money(shipping)


@then(parsers.parse('the {source} order pays by {method} with "{label}" at R$ {unit_price} and totals R$ {total}'))
def order_pays_with_one_method(
    planned: PlannedFixture, source: str, method: str, label: str, unit_price: str, total: str
) -> None:
    [order] = [order for order in planned.view.source_orders if order.source == source]
    assert order.payment_method == method
    [item] = order.items
    assert (item.line_label, item.payment_method, item.unit_price) == (label, method, _money(unit_price))
    assert order.total == _money(total)


@then(parsers.parse("the total is R$ {total}"))
def plan_total(planned: PlannedFixture, total: str) -> None:
    assert planned.view.pay_now == _money(total)


@then(parsers.parse("the PIX unit price is {unit_price}"))
def pix_unit_price(planned: PlannedFixture, unit_price: str) -> None:
    [order] = planned.view.source_orders
    [item] = order.items
    assert (order.payment_method, item.payment_method, item.unit_price) == ("pix", "pix", _money(unit_price))


@then("only card is allowed for it")
def only_card_is_allowed(planned: PlannedFixture) -> None:
    # The Kabum rule of this scenario proves that a source's PIX rule never prices another source's listing.
    [order] = planned.view.source_orders
    assert (order.source, order.payment_method) == ("Terabyte", "card")
    [item] = order.items
    assert (item.payment_method, item.unit_price) == ("card", Money.of("899.00"))


@then(parsers.re(rf"the {CODE} discount is R\$ (?P<discount>[\d,.]+)"))
def coupon_discount(planned: PlannedFixture, code: str, discount: str) -> None:
    [applied_coupon] = [coupon for coupon in _applied_coupons(planned.view) if coupon.code == code]
    assert applied_coupon.discount == _money(discount)


@then(parsers.re(rf"{CODE} is not (?:applied|used)"))
def coupon_not_applied(planned: PlannedFixture, code: str) -> None:
    assert all(coupon.code != code for coupon in _applied_coupons(planned.view))


@then(parsers.re(rf"only {CODE} applies, discount R\$ (?P<discount>[\d,.]+), pay now R\$ (?P<pay_now>[\d,.]+)"))
def only_coupon_applies(planned: PlannedFixture, code: str, discount: str, pay_now: str) -> None:
    assert [(coupon.code, coupon.discount) for coupon in _applied_coupons(planned.view)] == [(code, _money(discount))]
    assert planned.view.pay_now == _money(pay_now)


@then(parsers.re(rf"{CODE} is applied to (?P<count>\d+) orders?"))
def coupon_applied_to_orders(planned: PlannedFixture, code: str, count: str) -> None:
    orders_with_the_code = [
        order for order in planned.view.source_orders if any(coupon.code == code for coupon in order.coupons)
    ]
    assert len(orders_with_the_code) == int(count)


@then(
    parsers.re(
        rf"shipping R\$ (?P<shipping>{AMOUNT}), {CODE} discount R\$ (?P<discount>{AMOUNT}), "
        rf"pay now R\$ (?P<pay_now>{AMOUNT})"
    )
)
def single_order_shipping_coupon_and_pay_now(
    planned: PlannedFixture, shipping: str, code: str, discount: str, pay_now: str
) -> None:
    [order] = planned.view.source_orders
    assert order.shipping == _money(shipping)
    assert [(coupon.code, coupon.discount) for coupon in order.coupons] == [(code, _money(discount))]
    assert planned.view.pay_now == _money(pay_now)


@then(parsers.re(rf"{CODE} waives the (?P<source>[\w ]+?) shipping"))
def free_shipping_coupon_waives_the_shipping(planned: PlannedFixture, code: str, source: str) -> None:
    [order] = [order for order in planned.view.source_orders if order.source == source]
    assert order.free_shipping_coupon == code


@then(
    parsers.re(
        rf"the primary total includes -(?P<primary>{AMOUNT}) only and the optimistic total -(?P<optimistic>{AMOUNT})"
    )
)
def primary_and_optimistic_discounts(planned: PlannedFixture, primary: str, optimistic: str) -> None:
    orders = planned.view.source_orders
    assert Money.total(order.discount for order in orders) == _money(primary)
    assert Money.total(order.optimistic.discount for order in orders) == _money(optimistic)
    assert planned.view.pay_now == Money.total(order.subtotal + order.shipping for order in orders) - _money(primary)
    assert planned.view.optimistic_pay_now == Money.total(
        order.subtotal + order.optimistic.shipping for order in orders
    ) - _money(optimistic)


@then(parsers.re(rf"{CODE} is excluded from both totals"))
def coupon_excluded_from_both_totals(planned: PlannedFixture, code: str) -> None:
    for order in planned.view.source_orders:
        discount_codes = [coupon.code for coupon in (*order.coupons, *order.optimistic.coupons)]
        free_shipping_codes = [order.free_shipping_coupon, order.optimistic.free_shipping_coupon]
        assert code not in discount_codes
        assert code not in free_shipping_codes


@then(parsers.parse("the optimistic total is R$ {total}"))
def optimistic_plan_total(planned: PlannedFixture, total: str) -> None:
    assert planned.view.optimistic_pay_now == _money(total)


@then(
    parsers.re(
        rf"pay now R\$ (?P<pay_now>{AMOUNT}), cashback R\$ (?P<cashback>{AMOUNT}), "
        rf"real total R\$ (?P<real_total>{AMOUNT})"
    )
)
def pay_now_cashback_and_real_total(planned: PlannedFixture, pay_now: str, cashback: str, real_total: str) -> None:
    view = planned.view
    assert (view.pay_now, view.cashback, view.real_total) == (_money(pay_now), _money(cashback), _money(real_total))
    assert all(order.real_total == order.total - order.cashback for order in view.source_orders)


@then(parsers.re(rf"cashback R\$ (?P<cashback>{AMOUNT}) and real total R\$ (?P<real_total>{AMOUNT})"))
def cashback_and_real_total(planned: PlannedFixture, cashback: str, real_total: str) -> None:
    view = planned.view
    assert (view.cashback, view.real_total) == (_money(cashback), _money(real_total))
    assert view.real_total == view.pay_now - view.cashback


@then(parsers.re(rf"that order's cashback is R\$ (?P<cashback>{AMOUNT})"))
def single_order_cashback(planned: PlannedFixture, cashback: str) -> None:
    [order] = planned.view.source_orders
    assert order.cashback == _money(cashback)
    if order.cashback.is_zero():
        assert order.earned_cashback == ()


@then(parsers.re(rf"the (?P<source>[\w ]+?) order earns R\$ (?P<amount>{AMOUNT}) from (?P<provider>[^ ]+)"))
def order_earns_cashback_from_one_provider(planned: PlannedFixture, source: str, amount: str, provider: str) -> None:
    [order] = [order for order in planned.view.source_orders if order.source == source]
    assert [(earned.provider, earned.amount) for earned in order.earned_cashback] == [(provider, _money(amount))]


@then(
    parsers.re(
        rf"the (?P<source>[\w ]+?) order earns R\$ (?P<first>{AMOUNT}) from (?P<first_provider>\S+) "
        rf"and R\$ (?P<second>{AMOUNT}) from (?P<second_provider>\S+)"
    )
)
def order_earns_cashback_from_two_providers(
    planned: PlannedFixture, source: str, first: str, first_provider: str, second: str, second_provider: str
) -> None:
    [order] = [order for order in planned.view.source_orders if order.source == source]
    assert [(earned.provider, earned.amount) for earned in order.earned_cashback] == [
        (first_provider, _money(first)),
        (second_provider, _money(second)),
    ]


@then(
    parsers.re(
        r'"(?P<label>[^"]+)" x(?P<quantity>\d+) appears under Extras without refs '
        rf"and the real total is R\$ (?P<real_total>{AMOUNT})"
    )
)
def extra_appears_without_refs(planned: PlannedFixture, label: str, quantity: str, real_total: str) -> None:
    [extra] = _extras(planned.view)
    assert (extra.label, extra.quantity) == (label, int(quantity))
    assert not hasattr(extra, "refs")
    assert planned.view.real_total == _money(real_total)


@then(parsers.re(rf"no extras are added and the real total is R\$ (?P<real_total>{AMOUNT})"))
def no_extras_are_added(planned: PlannedFixture, real_total: str) -> None:
    assert _extras(planned.view) == []
    assert planned.view.real_total == _money(real_total)


@then(parsers.re(r'the plan buys exactly (?P<quantity>\d+) needed units of "(?P<label>[^"]+)"'))
def needed_units_of_a_line(planned: PlannedFixture, quantity: str, label: str) -> None:
    items = [item for order in planned.view.source_orders for item in order.items if item.line_label == label]
    assert sum(item.quantity for item in items) == int(quantity)


@then(parsers.re(r'the needed units of "(?P<label>[^"]+)" keep the refs "(?P<refs>[^"]+)"'))
def needed_units_keep_their_refs(planned: PlannedFixture, label: str, refs: str) -> None:
    items = [item for order in planned.view.source_orders for item in order.items if item.line_label == label]
    assert [item.refs for item in items] == [tuple(refs.split(", "))]


@then(
    parsers.re(
        rf'the plan buys "(?P<label>[^"]+)" from (?P<source>\w+) at R\$ (?P<price>{AMOUNT}) '
        rf"for a real total of R\$ (?P<real_total>{AMOUNT})"
    )
)
def plan_buys_one_item(planned: PlannedFixture, label: str, source: str, price: str, real_total: str) -> None:
    [order] = planned.view.source_orders
    [item] = order.items
    assert (order.source, item.line_label, item.quantity, item.unit_price) == (source, label, 1, _money(price))
    assert planned.view.real_total == _money(real_total)


@then(parsers.re(rf"the plan (?P<usage>uses|does not use) stale data and is as of (?P<moment>{MOMENT})"))
def plan_data_freshness(planned: PlannedFixture, usage: str, moment: str) -> None:
    assert (planned.view.uses_stale_data, planned.view.data_as_of) == (usage == "uses", _moment(moment))


@then(parsers.re(r'(?P<units>\d+) units? of "(?P<label>[^"]+)" comes? from (?P<source>\w+)'))
def units_of_a_line_from_a_source(planned: PlannedFixture, units: str, label: str, source: str) -> None:
    bought = [
        item.quantity
        for order in planned.view.source_orders
        if order.source == source
        for item in order.items
        if item.line_label == label
    ]
    assert sum(bought) == int(units)


@then(parsers.re(rf"the real total is R\$ (?P<real_total>{AMOUNT})"))
def plan_real_total(planned: PlannedFixture, real_total: str) -> None:
    assert planned.view.real_total == _money(real_total)


@then("the deadline is met with no late items")
def deadline_met(planned: PlannedFixture) -> None:
    assert planned.view.deadline_met is planned.created.deadline_met is True
    assert planned.view.late_items == ()


@then(parsers.re(r'the deadline is missed with late items "(?P<late_items>[^"]+)"'))
def deadline_missed(planned: PlannedFixture, late_items: str) -> None:
    assert planned.view.deadline_met is planned.created.deadline_met is False
    assert ", ".join(f"{late.label}: {late.days_late} days" for late in planned.view.late_items) == late_items


@then(parsers.re(r'"(?P<label>[^"]+)" is unfulfillable with "(?P<description>[^"]+)"'))
def line_is_unfulfillable(planned: PlannedFixture, label: str, description: str) -> None:
    assert [(line.label, line.description) for line in planned.view.unfulfillable_lines] == [(label, description)]


@then("the plan is incomplete")
def plan_is_incomplete(planned: PlannedFixture) -> None:
    assert planned.view.is_complete is planned.created.is_complete is False


@then("the plan is complete and proven optimal")
def plan_is_complete_and_proven_optimal(planned: PlannedFixture) -> None:
    assert planned.view.is_complete is planned.created.is_complete is True
    assert planned.view.proven_optimal is planned.created.proven_optimal is True
    assert planned.view.unfulfillable_lines == ()


@then(
    parsers.re(
        rf"the cheapest single store is (?P<source>\w+) at R\$ (?P<total>{AMOUNT}), "
        rf"saving R\$ (?P<saving>{AMOUNT}) \((?P<percent>[\d.]+)%\)"
    )
)
def cheapest_single_store(planned: PlannedFixture, source: str, total: str, saving: str, percent: str) -> None:
    store = planned.view.single_store
    assert store is not None
    assert (store.source, store.display_name, store.total) == (source, source, _money(total))
    assert (store.saving, store.saving_percent) == (_money(saving), Decimal(percent))


@then("the cheapest single store is n/a")
def no_single_store(planned: PlannedFixture) -> None:
    assert planned.view.single_store is None


@then(
    parsers.re(
        rf"the cheapest offer per item totals R\$ (?P<total>{AMOUNT}), "
        rf"saving R\$ (?P<saving>{AMOUNT}) \((?P<percent>[\d.]+)%\)"
    )
)
def cheapest_offer_per_item(planned: PlannedFixture, total: str, saving: str, percent: str) -> None:
    baseline = planned.view.cheapest_per_item
    assert baseline is not None
    assert baseline.total == _money(total)
    assert (baseline.saving, baseline.saving_percent) == (_money(saving), Decimal(percent))


@then(parsers.re(r"every item comes from (?P<source>\w+) in 1 order"))
def every_item_comes_from_one_source(planned: PlannedFixture, fixture_document: FixtureDocument, source: str) -> None:
    [order] = planned.view.source_orders
    assert order.source == source
    assert len(order.items) == len(fixture_document["shopping_list"]["lines"])


@then("the plan buys all 50 lines and is not proven optimal")
def plan_of_every_line_without_proof(planned: PlannedFixture, fixture_document: FixtureDocument) -> None:
    assert len(fixture_document["offers"]) == 500
    bought_lines = {item.line_number for order in planned.view.source_orders for item in order.items}
    assert bought_lines == set(range(1, 51))
    assert planned.view.proven_optimal is planned.created.proven_optimal is False
    assert planned.view.single_store is None


@then(parsers.re(r'every planned item of "(?P<label>[^"]+)" has exactly the refs "(?P<refs>[^"]+)"'))
def every_planned_item_echoes_its_refs(planned: PlannedFixture, label: str, refs: str) -> None:
    items = [item for order in planned.view.source_orders for item in order.items if item.line_label == label]
    assert items
    assert all(item.refs == tuple(refs.split(", ")) for item in items)


@then("the plan shows 0 listings awaiting review and no notice")
def no_listing_awaits_review(planned: PlannedFixture) -> None:
    assert (planned.view.listings_awaiting_review, planned.view.awaiting_review_notice) == (0, None)


@then("the ListPlans query returns it with its total and creation time")
def list_plans_returns_the_plan(planned: PlannedFixture) -> None:
    # A fresh engine and mediator prove the plan was read back from the database file, not from memory.
    engine = create_database_engine(planned.database_file)
    try:
        mediator = build_mediator(
            engine=engine,
            clock=FakeClock(PLANNING_INSTANT),
            offer_catalog=InMemoryOfferCatalog((), ()),
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=InMemorySourceConnectors({}),
        )
        summaries = _value_of(mediator.send(ListPlans()))
    finally:
        engine.dispose()

    assert len(summaries) == 1
    summary = summaries[0]
    assert summary.buy_plan_id == planned.created.buy_plan_id
    assert summary.pay_now == Money.of("3177.00")
    assert summary.created_at == PLANNING_INSTANT


def _plan(fixture_document: FixtureDocument, tmp_path: Path, planning_instant: datetime) -> PlannedFixture:
    fixture_file = tmp_path / "fixture.json"
    fixture_file.write_text(json.dumps(fixture_document), encoding="utf-8")
    fixture = _value_of(load_planning_fixture(fixture_file))
    database_file = tmp_path / "cava.db"
    engine = create_database_engine(database_file)
    try:
        upgrade_database(engine)
        mediator = build_mediator(
            engine=engine,
            clock=FakeClock(planning_instant),
            offer_catalog=fixture.offer_catalog,
            coupon_catalog=fixture.coupon_catalog,
            cashback_catalog=fixture.cashback_catalog,
            source_connectors=InMemorySourceConnectors({}),
        )
        created = _value_of(mediator.send(fixture.create_buy_plan))
        view = _value_of(mediator.send(GetPlan(created.buy_plan_id)))
    finally:
        engine.dispose()
    return PlannedFixture(created, view, database_file)


def _add_line(fixture_document: FixtureDocument, label: str, quantity: int) -> str:
    product = _product_of(label)
    fixture_document["shopping_list"]["lines"].append(
        {"label": label, "quantity": quantity, "accepted_products": [product]}
    )
    return product


def _line_labelled(fixture_document: FixtureDocument, label: str) -> dict[str, Any]:
    [line] = [line for line in fixture_document["shopping_list"]["lines"] if line["label"] == label]
    found: dict[str, Any] = line
    return found


def _product_of(label: str) -> str:
    return label.lower().replace(" ", "-")


def _product_of_line_starting_with(fixture_document: FixtureDocument, short_name: str) -> str:
    """The product of the single shopping-list line whose label's first word is short_name ("SSD" for "SSD 1TB")."""
    [product] = [
        line["accepted_products"][0]
        for line in fixture_document["shopping_list"]["lines"]
        if line["label"].split()[0] == short_name
    ]
    product_id: str = product
    return product_id


def _add_listing(
    fixture_document: FixtureDocument, source: str, card_price: str, *, unit_prices: dict[str, str] | None = None
) -> None:
    _add_order_group(fixture_document, source, "0.00")
    _add_offer(fixture_document, source, _last_line_product(fixture_document), card_price, unit_prices=unit_prices)


def _last_line_product(fixture_document: FixtureDocument) -> str:
    product: str = fixture_document["shopping_list"]["lines"][-1]["accepted_products"][0]
    return product


def _add_order_group(
    fixture_document: FixtureDocument,
    source: str,
    fee: str,
    *,
    seller: str | None = None,
    free_shipping_threshold: str | None = None,
) -> None:
    if all((group["source"], group.get("seller")) != (source, seller) for group in fixture_document["order_groups"]):
        group = {"source": source, "shipping_fee": _fixture_money(fee)}
        if seller is not None:
            group["seller"] = seller
        if free_shipping_threshold is not None:
            group["free_shipping_threshold"] = _fixture_money(free_shipping_threshold)
        fixture_document["order_groups"].append(group)


def _add_offer(
    fixture_document: FixtureDocument,
    source: str,
    product: str,
    price: str,
    *,
    stock: int | None = None,
    per_customer_limit: int | None = None,
    unit_prices: dict[str, str] | None = None,
    seller: str | None = None,
    condition: str | None = None,
    seen_at: str = OFFERS_SEEN_AT,
    expected_arrival: str | None = None,
) -> None:
    """unit_prices, keyed by payment method, replaces the default card-only price."""
    offer: FixtureDocument = {
        "id": f"{source.lower()}-{product}"
        if seller is None
        else f"{source}-{seller}-{product}".lower().replace(" ", "-"),
        "product": product,
        "source": source,
        "unit_prices": {
            method: _fixture_money(method_price) for method, method_price in (unit_prices or {"card": price}).items()
        },
        "stock": stock,
        "per_customer_limit": per_customer_limit,
        "seen_at": seen_at,
        "expected_arrival": expected_arrival,
    }
    if condition is not None:
        offer["condition"] = condition
    if seller is not None:
        offer["seller"] = seller
    fixture_document["offers"].append(offer)


def _add_coupon(
    fixture_document: FixtureDocument,
    code: str,
    discount: dict[str, Any],
    *,
    minimum: dict[str, str] | None = None,
    stackable: bool | None = None,
    expires_at: str | None = None,
    eligible_products: list[str] | None = None,
    verification: str = "verified",
    eligibility_known: bool | None = None,
    cashback_provider: str | None = None,
) -> None:
    """The coupon belongs to the source of the last added offer."""
    coupon: FixtureDocument = {
        "code": code,
        "source": fixture_document["offers"][-1]["source"],
        "discount": discount,
        "verification": verification,
    }
    optional_terms = {
        "minimum": minimum,
        "stackable": stackable,
        "expires_at": expires_at,
        "eligible_products": eligible_products,
        "eligibility_known": eligibility_known,
        "cashback_provider": cashback_provider,
    }
    coupon |= {key: value for key, value in optional_terms.items() if value is not None}
    fixture_document.setdefault("coupons", []).append(coupon)


def _add_cashback_rule(
    fixture_document: FixtureDocument,
    source: str,
    provider: str,
    kind: str,
    percent: str,
    *,
    cap: str | None = None,
    minimum: str | None = None,
) -> None:
    rule: FixtureDocument = {"source": source, "provider": provider, "kind": kind, "percent": percent}
    if cap is not None:
        rule["cap"] = _fixture_money(cap)
    if minimum is not None:
        rule["minimum"] = _fixture_money(minimum)
    fixture_document.setdefault("cashback_rules", []).append(rule)


def _applied_coupons(view: BuyPlanView) -> list[AppliedCouponView]:
    return [coupon for order in view.source_orders for coupon in order.coupons]


def _extras(view: BuyPlanView) -> list[ExtraItemView]:
    return [extra for order in view.source_orders for extra in order.extras]


def _units_from(view: BuyPlanView, source: str) -> int:
    return sum(item.quantity for order in view.source_orders if order.source == source for item in order.items)


def _money(us_formatted_amount: str) -> Money:
    """The Gherkin writes amounts in US format ("1,049.00")."""
    return Money.of(us_formatted_amount.replace(",", ""))


def _moment(day_first_text: str) -> datetime:
    """The Gherkin writes business-time moments as "20/12/2026 10:00"."""
    return datetime.strptime(day_first_text, "%d/%m/%Y %H:%M").replace(tzinfo=BUSINESS_TIME_ZONE)


def _day(day_first_text: str) -> date:
    return datetime.strptime(day_first_text, "%d/%m/%Y").date()


def _fixture_money(us_formatted_amount: str) -> str:
    return str(_money(us_formatted_amount).amount)


def _pt_br_digits(us_formatted_amount: str) -> str:
    return us_formatted_amount.translate(str.maketrans(",.", ".,"))


def _value_of[T](result: Result[T, Any]) -> T:
    match result:
        case Ok(value):
            return value
        case Err(error):
            raise AssertionError(f"expected Ok, got {error}")
