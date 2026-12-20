import json
from collections.abc import Set
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine
from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.in_memory import InMemoryOfferCatalog
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class PlanningFixture:
    create_buy_plan: CreateBuyPlan
    offer_catalog: InMemoryOfferCatalog


@dataclass(frozen=True, slots=True)
class FixtureRejected:
    source: str  # file path or "<text>"
    reason: str

    @property
    def message(self) -> str:
        return f"{self.source}: {self.reason}"


def load_planning_fixture(path: Path) -> Result[PlanningFixture, FixtureRejected]:
    return parse_planning_fixture(path.read_text(encoding="utf-8"), source=str(path))


def parse_planning_fixture(text: str, source: str = "<text>") -> Result[PlanningFixture, FixtureRejected]:
    # Walking an untyped JSON document is clearest when every helper raises at the first problem. This is the
    # module's single exception boundary: it turns those problems, and the invariant violations raised by domain
    # constructors and Money.of, into a FixtureRejected result.
    try:
        return Ok(_planning_fixture_from(json.loads(text)))
    except json.JSONDecodeError as invalid_json:
        return Err(FixtureRejected(source, f"invalid JSON: {invalid_json}"))
    except _FixtureProblem as problem:
        return Err(FixtureRejected(source, problem.reason))
    except (ValueError, TypeError) as invariant_violation:
        return Err(FixtureRejected(source, str(invariant_violation)))


class _FixtureProblem(Exception):  # noqa: N818 - internal signal, never escapes this module
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


type _JsonObject = dict[str, Any]

_PLANNING_MODES: dict[str, Literal["purchase", "quote"]] = {"purchase": "purchase", "quote": "quote"}


def _planning_fixture_from(document: Any) -> PlanningFixture:
    where = "the document"
    fixture = _object(document, where, required={"shopping_list", "order_groups", "offers"}, optional={"pix_rules"})
    shipping_rules = [
        _shipping_rule_from(group, f"order_groups[{index}]")
        for index, group in enumerate(_require_list(fixture, "order_groups", where))
    ]
    offers = [
        _offer_from(offer, f"offers[{index}]") for index, offer in enumerate(_require_list(fixture, "offers", where))
    ]
    pix_rules = [
        _pix_rule_from(rule, f"pix_rules[{index}]")
        for index, rule in enumerate(_require_list(fixture, "pix_rules", where) if "pix_rules" in fixture else [])
    ]
    _reject_duplicates([rule.order_group.display_name for rule in shipping_rules], "order group")
    _reject_duplicates([offer.offer_id.value for offer in offers], "offer id")
    _reject_duplicates([rule.source for rule in pix_rules], "PIX rule source")
    return PlanningFixture(
        create_buy_plan=_create_buy_plan_from(fixture["shopping_list"], "shopping_list"),
        offer_catalog=InMemoryOfferCatalog(offers, shipping_rules, pix_rules),
    )


def _create_buy_plan_from(value: Any, where: str) -> CreateBuyPlan:
    shopping_list = _object(value, where, required={"name", "lines"}, optional={"mode"})
    mode_text = _optional_str(shopping_list, "mode", where) or "purchase"
    if mode_text not in _PLANNING_MODES:
        raise _FixtureProblem(f"unknown mode '{mode_text}' in {where}")
    return CreateBuyPlan(
        list_name=_require_str(shopping_list, "name", where),
        lines=tuple(
            _shopping_list_line_from(line, f"{where}.lines[{index}]")
            for index, line in enumerate(_require_list(shopping_list, "lines", where))
        ),
        mode=_PLANNING_MODES[mode_text],
    )


def _shopping_list_line_from(value: Any, where: str) -> ShoppingListLine:
    line = _object(value, where, required={"label", "quantity", "accepted_products"}, optional={"used_allowed", "refs"})
    return ShoppingListLine(
        label=_require_str(line, "label", where),
        quantity=_require_int(line, "quantity", where),
        accepted_products=_str_tuple(line, "accepted_products", where),
        used_allowed=_optional_bool(line, "used_allowed", where, default=False),
        refs=_str_tuple(line, "refs", where) if "refs" in line else (),
    )


def _shipping_rule_from(value: Any, where: str) -> ShippingRule:
    group = _object(value, where, required={"source", "shipping_fee"}, optional={"seller"})
    return ShippingRule(
        order_group=OrderGroup(_require_str(group, "source", where), _optional_str(group, "seller", where)),
        fee=Money.of(_require_str(group, "shipping_fee", where)),
    )


def _pix_rule_from(value: Any, where: str) -> PixDiscountRule:
    rule = _object(value, where, required={"source", "discount_percent"})
    return PixDiscountRule(
        source=_require_str(rule, "source", where),
        discount_percent=_decimal_from(rule, "discount_percent", where),
    )


def _offer_from(value: Any, where: str) -> Offer:
    offer = _object(
        value,
        where,
        required={"id", "product", "source", "unit_prices", "seen_at"},
        optional={"seller", "condition", "stock", "per_customer_limit", "expected_arrival"},
    )
    condition_text = _optional_str(offer, "condition", where) or Condition.NEW.value
    expected_arrival_text = _optional_str(offer, "expected_arrival", where)
    return Offer(
        offer_id=OfferId(_require_str(offer, "id", where)),
        product_id=ProductId(_require_str(offer, "product", where)),
        order_group=OrderGroup(_require_str(offer, "source", where), _optional_str(offer, "seller", where)),
        condition=_enum_member(Condition, condition_text, f"condition in {where}"),
        unit_prices=_unit_prices_from(offer["unit_prices"], f"{where}.unit_prices"),
        stock=_optional_int(offer, "stock", where),
        per_customer_limit=_optional_int(offer, "per_customer_limit", where),
        seen_at=datetime.fromisoformat(_require_str(offer, "seen_at", where)),
        expected_arrival=None if expected_arrival_text is None else date.fromisoformat(expected_arrival_text),
    )


def _unit_prices_from(value: Any, where: str) -> frozendict[PaymentMethod, Money]:
    if not isinstance(value, dict):
        raise _FixtureProblem(f"{where} must be an object")
    unit_prices: dict[PaymentMethod, Money] = {}
    for method_text, price in value.items():
        if not isinstance(price, str):
            raise _FixtureProblem(f"'{method_text}' in {where} must be a decimal string")
        unit_prices[_enum_member(PaymentMethod, method_text, f"payment method in {where}")] = Money.of(price)
    return frozendict(unit_prices)


def _reject_duplicates(values: list[str], what: str) -> None:
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise _FixtureProblem(f"duplicate {what} '{value}'")
        seen.add(value)


def _object(value: Any, where: str, required: Set[str], optional: Set[str] = frozenset()) -> _JsonObject:
    if not isinstance(value, dict):
        raise _FixtureProblem(f"{where} must be an object")
    for key in value:
        if key not in required and key not in optional:
            raise _FixtureProblem(f"unknown key '{key}' in {where}")
    for key in sorted(required):
        if key not in value:
            raise _FixtureProblem(f"missing key '{key}' in {where}")
    return value


def _require_str(json_object: _JsonObject, key: str, where: str) -> str:
    value = json_object[key]
    if not isinstance(value, str):
        raise _FixtureProblem(f"'{key}' in {where} must be a string")
    return value


def _decimal_from(json_object: _JsonObject, key: str, where: str) -> Decimal:
    value = json_object[key]
    not_a_decimal_string = _FixtureProblem(f"'{key}' in {where} must be a decimal string")
    if not isinstance(value, str):
        raise not_a_decimal_string
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise not_a_decimal_string from None
    if not number.is_finite():
        raise not_a_decimal_string
    return number


def _optional_str(json_object: _JsonObject, key: str, where: str) -> str | None:
    value = json_object.get(key)
    if value is not None and not isinstance(value, str):
        raise _FixtureProblem(f"'{key}' in {where} must be a string or null")
    return value


def _require_int(json_object: _JsonObject, key: str, where: str) -> int:
    value = json_object[key]
    if isinstance(value, bool) or not isinstance(value, int):
        raise _FixtureProblem(f"'{key}' in {where} must be an integer")
    return value


def _optional_int(json_object: _JsonObject, key: str, where: str) -> int | None:
    value = json_object.get(key)
    if value is not None and (isinstance(value, bool) or not isinstance(value, int)):
        raise _FixtureProblem(f"'{key}' in {where} must be an integer or null")
    return value


def _optional_bool(json_object: _JsonObject, key: str, where: str, default: bool) -> bool:
    value = json_object.get(key, default)
    if not isinstance(value, bool):
        raise _FixtureProblem(f"'{key}' in {where} must be true or false")
    return value


def _require_list(json_object: _JsonObject, key: str, where: str) -> list[Any]:
    value = json_object[key]
    if not isinstance(value, list):
        raise _FixtureProblem(f"'{key}' in {where} must be a list")
    return value


def _str_tuple(json_object: _JsonObject, key: str, where: str) -> tuple[str, ...]:
    values = _require_list(json_object, key, where)
    if not all(isinstance(value, str) for value in values):
        raise _FixtureProblem(f"'{key}' in {where} must be a list of strings")
    return tuple(values)


def _enum_member[M: StrEnum](enum_type: type[M], text: str, what: str) -> M:
    for member in enum_type:
        if member.value == text:
            return member
    raise _FixtureProblem(f"unknown {what}: '{text}'")
