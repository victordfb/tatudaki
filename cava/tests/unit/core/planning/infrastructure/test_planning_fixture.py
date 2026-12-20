import copy
import json
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.domain.offer import OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.fixture.planning_fixture import (
    FixtureRejected,
    PlanningFixture,
    load_planning_fixture,
    parse_planning_fixture,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

KABUM = OrderGroup("Kabum")
RYZEN = ProductId("ryzen-5-7600")

PINNED_EXAMPLE: dict[str, Any] = {
    "shopping_list": {
        "name": "Ryzen split",
        "mode": "purchase",
        "lines": [
            {
                "label": "Ryzen 5 7600",
                "quantity": 3,
                "accepted_products": ["ryzen-5-7600"],
                "used_allowed": False,
                "refs": [],
            }
        ],
    },
    "order_groups": [{"source": "Kabum", "seller": None, "shipping_fee": "0.00"}],
    "offers": [
        {
            "id": "kabum-ryzen-5-7600",
            "product": "ryzen-5-7600",
            "source": "Kabum",
            "seller": None,
            "condition": "new",
            "unit_prices": {"card": "1049.00"},
            "stock": None,
            "per_customer_limit": 2,
            "seen_at": "2026-12-20T10:00:00-03:00",
            "expected_arrival": "2026-12-24",
        }
    ],
}

MINIMAL_DOCUMENT: dict[str, Any] = {
    "shopping_list": {"name": "Upgrade", "lines": [{"label": "SSD", "quantity": 1, "accepted_products": ["ssd"]}]},
    "order_groups": [{"source": "Mercado Livre", "shipping_fee": "12.50"}],
    "offers": [
        {
            "id": "ml-ssd",
            "product": "ssd",
            "source": "Mercado Livre",
            "unit_prices": {"pix": "280.00"},
            "seen_at": "2026-12-20T10:00:00-03:00",
        }
    ],
}


def parsed(document: dict[str, Any]) -> PlanningFixture:
    result = parse_planning_fixture(json.dumps(document))
    assert isinstance(result, Ok), result
    return result.value


def rejection_of(document: dict[str, Any]) -> str:
    result = parse_planning_fixture(json.dumps(document))
    assert isinstance(result, Err), result
    return result.error.reason


def test_the_pinned_example_becomes_a_command_and_a_catalog() -> None:
    fixture = parsed(PINNED_EXAMPLE)

    assert fixture.create_buy_plan == CreateBuyPlan(
        list_name="Ryzen split",
        lines=(ShoppingListLine("Ryzen 5 7600", 3, ("ryzen-5-7600",), used_allowed=False, refs=()),),
        mode="purchase",
    )
    [offer] = fixture.offer_catalog.offers_for(frozenset({RYZEN}))
    assert offer.offer_id == OfferId("kabum-ryzen-5-7600")
    assert offer.order_group == KABUM
    assert offer.condition is Condition.NEW
    assert offer.unit_prices == {PaymentMethod.CARD: Money.of("1049.00")}
    assert (offer.stock, offer.per_customer_limit) == (None, 2)
    assert offer.seen_at == datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
    assert offer.expected_arrival == date(2026, 12, 24)
    assert fixture.offer_catalog.shipping_rules_for(frozenset({KABUM})) == (ShippingRule(KABUM, Money.zero()),)


def test_optional_keys_take_their_defaults() -> None:
    fixture = parsed(MINIMAL_DOCUMENT)

    assert fixture.create_buy_plan == CreateBuyPlan("Upgrade", (ShoppingListLine("SSD", 1, ("ssd",)),), "purchase")
    [offer] = fixture.offer_catalog.offers_for(frozenset({ProductId("ssd")}))
    assert offer.order_group == OrderGroup("Mercado Livre", None)
    assert offer.condition is Condition.NEW
    assert (offer.stock, offer.per_customer_limit, offer.expected_arrival) == (None, None, None)


def test_sellers_refs_used_and_quote_mode_are_read() -> None:
    document = copy.deepcopy(MINIMAL_DOCUMENT)
    document["shopping_list"]["mode"] = "quote"
    document["shopping_list"]["lines"][0] |= {"used_allowed": True, "refs": ["store-line-7"]}
    document["order_groups"][0]["seller"] = "XYZ"
    document["offers"][0] |= {"seller": "XYZ", "condition": "used", "stock": 4}

    fixture = parsed(document)

    assert fixture.create_buy_plan.mode == "quote"
    assert fixture.create_buy_plan.lines[0] == ShoppingListLine("SSD", 1, ("ssd",), True, ("store-line-7",))
    [offer] = fixture.offer_catalog.offers_for(frozenset({ProductId("ssd")}))
    assert offer.order_group == OrderGroup("Mercado Livre", "XYZ")
    assert (offer.condition, offer.stock) == (Condition.USED, 4)


def test_line_business_rules_are_left_to_the_handler() -> None:
    document = copy.deepcopy(MINIMAL_DOCUMENT)
    document["shopping_list"]["lines"][0]["quantity"] = 0

    assert parsed(document).create_buy_plan.lines[0].quantity == 0


def test_an_offer_group_without_a_fee_is_left_to_the_handler() -> None:
    document = copy.deepcopy(MINIMAL_DOCUMENT)
    document["order_groups"] = []

    assert parsed(document).offer_catalog.shipping_rules_for(frozenset({OrderGroup("Mercado Livre")})) == ()


def test_pix_rules_are_read_and_price_card_only_offers_of_their_source() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["pix_rules"] = [
        {"source": "Kabum", "discount_percent": "10"},
        {"source": "Terabyte", "discount_percent": "12.5"},
    ]

    catalog = parsed(document).offer_catalog

    assert catalog.pix_rules_for(frozenset({"Kabum", "Terabyte"})) == (
        PixDiscountRule("Kabum", Decimal("10")),
        PixDiscountRule("Terabyte", Decimal("12.5")),
    )
    [offer] = catalog.offers_for(frozenset({RYZEN}))
    [rule] = catalog.pix_rules_for(frozenset({offer.order_group.source}))
    assert offer.with_pix_rule(rule).unit_prices[PaymentMethod.PIX] == Money.of("944.10")


def test_absent_pix_rules_mean_no_rules() -> None:
    assert parsed(PINNED_EXAMPLE).offer_catalog.pix_rules_for(frozenset({"Kabum"})) == ()


def test_invalid_json_is_rejected_with_its_source() -> None:
    result = parse_planning_fixture("{ not json", source="fixture.json")

    assert isinstance(result, Err)
    assert result.error.source == "fixture.json"
    assert result.error.reason.startswith("invalid JSON")
    assert result.error.message.startswith("fixture.json: invalid JSON")


type Mutation = Callable[[dict[str, Any]], None]


def without(path: tuple[str | int, ...], key: str) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        del _at(document, path)[key]

    return mutate


def setting(path: tuple[str | int, ...], key: str, value: Any) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        _at(document, path)[key] = value

    return mutate


def appending(key: str, index: int) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document[key].append(copy.deepcopy(document[key][index]))

    return mutate


def _at(document: dict[str, Any], path: tuple[str | int, ...]) -> Any:
    node: Any = document
    for step in path:
        node = node[step]
    return node


OFFER = ("offers", 0)
LINE = ("shopping_list", "lines", 0)
PIX_RULE = ("pix_rules", 0)


def with_pix_rule(mutation: Mutation | None = None) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["pix_rules"] = [{"source": "Kabum", "discount_percent": "10"}]
        if mutation is not None:
            mutation(document)

    return mutate


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        (without((), "offers"), "missing key 'offers' in the document"),
        (without(("shopping_list",), "name"), "missing key 'name' in shopping_list"),
        (without(LINE, "quantity"), "missing key 'quantity' in shopping_list.lines[0]"),
        (without(("order_groups", 0), "shipping_fee"), "missing key 'shipping_fee' in order_groups[0]"),
        (without(OFFER, "seen_at"), "missing key 'seen_at' in offers[0]"),
        (setting(OFFER, "per_customer_limt", 2), "unknown key 'per_customer_limt' in offers[0]"),
        (setting((), "notes", "x"), "unknown key 'notes' in the document"),
        (setting(LINE, "qty", 1), "unknown key 'qty' in shopping_list.lines[0]"),
        (setting(LINE, "quantity", "3"), "'quantity' in shopping_list.lines[0] must be an integer"),
        (setting(LINE, "quantity", True), "'quantity' in shopping_list.lines[0] must be an integer"),
        (setting(LINE, "accepted_products", "ryzen"), "'accepted_products' in shopping_list.lines[0] must be a list"),
        (setting(OFFER, "stock", 1.5), "'stock' in offers[0] must be an integer or null"),
        (setting((), "shopping_list", []), "shopping_list must be an object"),
        (setting(("shopping_list",), "mode", "maybe"), "unknown mode 'maybe' in shopping_list"),
        (setting(OFFER, "condition", "refurbished"), "unknown condition in offers[0]: 'refurbished'"),
        (
            setting(OFFER, "unit_prices", {"boleto": "1.00"}),
            "unknown payment method in offers[0].unit_prices: 'boleto'",
        ),
        (setting(OFFER, "unit_prices", {"card": 1049}), "'card' in offers[0].unit_prices must be a decimal string"),
        (setting(OFFER, "unit_prices", {"card": "mil"}), '"mil" is not a decimal amount'),
        (setting(OFFER, "unit_prices", {"card": "0.00"}), "non-positive card price"),
        (setting(OFFER, "unit_prices", {}), "has no price"),
        (setting(("order_groups", 0), "shipping_fee", "-1.00"), "cannot be negative"),
        (setting(OFFER, "stock", -1), "negative stock"),
        (setting(OFFER, "seen_at", "2026-12-20T10:00:00"), "naive datetime"),
        (setting(OFFER, "seen_at", "yesterday"), "yesterday"),
        (setting(OFFER, "expected_arrival", "24/12/2026"), "24/12/2026"),
        (appending("offers", 0), "duplicate offer id 'kabum-ryzen-5-7600'"),
        (appending("order_groups", 0), "duplicate order group 'Kabum'"),
        (
            setting(OFFER, "unit_prices", {"card_10x": "104.90"}),
            "unknown payment method in offers[0].unit_prices: 'card_10x'",
        ),
        (setting((), "pix_rules", {}), "'pix_rules' in the document must be a list"),
        (with_pix_rule(appending("pix_rules", 0)), "duplicate PIX rule source 'Kabum'"),
        (with_pix_rule(without(PIX_RULE, "discount_percent")), "missing key 'discount_percent' in pix_rules[0]"),
        (with_pix_rule(without(PIX_RULE, "source")), "missing key 'source' in pix_rules[0]"),
        (with_pix_rule(setting(PIX_RULE, "seller", "XYZ")), "unknown key 'seller' in pix_rules[0]"),
        (
            with_pix_rule(setting(PIX_RULE, "discount_percent", 10)),
            "'discount_percent' in pix_rules[0] must be a decimal string",
        ),
        (
            with_pix_rule(setting(PIX_RULE, "discount_percent", "abc")),
            "'discount_percent' in pix_rules[0] must be a decimal string",
        ),
        (
            with_pix_rule(setting(PIX_RULE, "discount_percent", "NaN")),
            "'discount_percent' in pix_rules[0] must be a decimal string",
        ),
        (
            with_pix_rule(setting(PIX_RULE, "discount_percent", "Infinity")),
            "'discount_percent' in pix_rules[0] must be a decimal string",
        ),
        (with_pix_rule(setting(PIX_RULE, "discount_percent", "0")), "PIX discount of Kabum must be between 0 and 100"),
        (
            with_pix_rule(setting(PIX_RULE, "discount_percent", "100")),
            "PIX discount of Kabum must be between 0 and 100",
        ),
        (with_pix_rule(setting(PIX_RULE, "source", " ")), "a PIX rule needs a source"),
    ],
)
def test_malformed_documents_are_rejected(mutation: Mutation, expected_reason: str) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    mutation(document)

    assert expected_reason in rejection_of(document)


def test_load_reads_a_file_and_names_it_in_rejections(tmp_path: Path) -> None:
    fixture_file = tmp_path / "fixture.json"
    fixture_file.write_text(json.dumps(PINNED_EXAMPLE), encoding="utf-8")
    broken_file = tmp_path / "broken.json"
    broken_file.write_text("[]", encoding="utf-8")

    loaded = load_planning_fixture(fixture_file)
    rejected = load_planning_fixture(broken_file)

    assert isinstance(loaded, Ok)
    assert loaded.value.create_buy_plan == parsed(PINNED_EXAMPLE).create_buy_plan
    assert rejected == Err(FixtureRejected(str(broken_file), "the document must be an object"))
