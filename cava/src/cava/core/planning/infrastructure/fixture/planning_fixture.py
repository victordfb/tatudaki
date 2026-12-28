import json
from collections.abc import Set
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine, UsefulExtraItem
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponDiscount,
    CouponMinimum,
    CouponMinimumBase,
    CouponPriceBase,
    CouponPriceBaseRule,
    CouponVerification,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.offer import FeeCharge, Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.shopping_list import DEFAULT_EXTRA_UNITS_CAP
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class PlanningFixture:
    create_buy_plan: CreateBuyPlan
    offer_catalog: InMemoryOfferCatalog
    coupon_catalog: InMemoryCouponCatalog
    cashback_catalog: InMemoryCashbackCatalog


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
    fixture = _object(
        document,
        where,
        required={"shopping_list", "order_groups", "offers"},
        optional={
            "pix_rules",
            "coupons",
            "coupon_price_bases",
            "cashback_rules",
            "cashback_providers",
            "include_stale",
            "failing_sources",
        },
    )
    shipping_rules = [
        _shipping_rule_from(group, f"order_groups[{index}]")
        for index, group in enumerate(_require_list(fixture, "order_groups", where))
    ]
    offers = [
        _offer_from(offer, f"offers[{index}]") for index, offer in enumerate(_require_list(fixture, "offers", where))
    ]
    pix_rules = [
        _pix_rule_from(rule, f"pix_rules[{index}]")
        for index, rule in enumerate(_optional_list(fixture, "pix_rules", where))
    ]
    _reject_duplicates([rule.order_group.display_name for rule in shipping_rules], "order group")
    _reject_duplicates([offer.offer_id.value for offer in offers], "offer id")
    _reject_duplicates([rule.source for rule in pix_rules], "PIX rule source")
    coupons = [
        _coupon_from(coupon, f"coupons[{index}]")
        for index, coupon in enumerate(_optional_list(fixture, "coupons", where))
    ]
    coupon_price_bases = [
        _coupon_price_base_from(rule, f"coupon_price_bases[{index}]")
        for index, rule in enumerate(_optional_list(fixture, "coupon_price_bases", where))
    ]
    _reject_duplicates([f"{coupon.code.value} at {coupon.order_group.display_name}" for coupon in coupons], "coupon")
    _reject_conflicting_multi_use(coupons)
    _reject_duplicates([rule.source for rule in coupon_price_bases], "coupon price base source")
    provider_switches = [
        _cashback_provider_switch_from(switch, f"cashback_providers[{index}]")
        for index, switch in enumerate(_optional_list(fixture, "cashback_providers", where))
    ]
    _reject_duplicates([provider for provider, _ in provider_switches], "cashback provider")
    enabled_by_provider = dict(provider_switches)
    cashback_rules = [
        _cashback_rule_from(rule, f"cashback_rules[{index}]", enabled_by_provider)
        for index, rule in enumerate(_optional_list(fixture, "cashback_rules", where))
    ]
    _reject_duplicates([f"{rule.provider} at {rule.source}" for rule in cashback_rules], "cashback rule")
    return PlanningFixture(
        create_buy_plan=_create_buy_plan_from(
            fixture["shopping_list"],
            "shopping_list",
            include_stale=_optional_bool(fixture, "include_stale", where, default=False),
        ),
        offer_catalog=InMemoryOfferCatalog(
            offers, shipping_rules, pix_rules, failing_sources=_failing_sources_from(fixture, where)
        ),
        coupon_catalog=InMemoryCouponCatalog(coupons, coupon_price_bases),
        cashback_catalog=InMemoryCashbackCatalog(cashback_rules),
    )


def _failing_sources_from(fixture: _JsonObject, where: str) -> tuple[str, ...]:
    failing_sources = _str_tuple(fixture, "failing_sources", where) if "failing_sources" in fixture else ()
    if any(not source.strip() for source in failing_sources):
        raise _FixtureProblem(f"'failing_sources' in {where} has a blank source")
    _reject_duplicates(list(failing_sources), "failing source")
    return failing_sources


def _create_buy_plan_from(value: Any, where: str, *, include_stale: bool) -> CreateBuyPlan:
    shopping_list = _object(value, where, required={"name", "lines"}, optional={"mode", "useful_extras", "deadline"})
    deadline_text = _optional_str(shopping_list, "deadline", where)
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
        useful_extras=tuple(
            _useful_extra_from(extra, f"{where}.useful_extras[{index}]")
            for index, extra in enumerate(_optional_list(shopping_list, "useful_extras", where))
        ),
        include_stale=include_stale,
        deadline=None if deadline_text is None else date.fromisoformat(deadline_text),
    )


def _shopping_list_line_from(value: Any, where: str) -> ShoppingListLine:
    line = _object(
        value,
        where,
        required={"label", "quantity", "accepted_products"},
        optional={"used_allowed", "refs", "extra_units_cap"},
    )
    return ShoppingListLine(
        label=_require_str(line, "label", where),
        quantity=_require_int(line, "quantity", where),
        accepted_products=_str_tuple(line, "accepted_products", where),
        used_allowed=_optional_bool(line, "used_allowed", where, default=False),
        refs=_str_tuple(line, "refs", where) if "refs" in line else (),
        extra_units_cap=_require_int(line, "extra_units_cap", where)
        if "extra_units_cap" in line
        else DEFAULT_EXTRA_UNITS_CAP,
    )


def _useful_extra_from(value: Any, where: str) -> UsefulExtraItem:
    extra = _object(value, where, required={"label", "accepted_products"})
    return UsefulExtraItem(
        label=_require_str(extra, "label", where),
        accepted_products=_str_tuple(extra, "accepted_products", where),
    )


def _shipping_rule_from(value: Any, where: str) -> ShippingRule:
    group = _object(
        value,
        where,
        required={"source", "shipping_fee"},
        optional={"seller", "free_shipping_threshold", "charge"},
    )
    threshold_text = _optional_str(group, "free_shipping_threshold", where)
    charge_text = _optional_str(group, "charge", where)
    return ShippingRule(
        order_group=OrderGroup(_require_str(group, "source", where), _optional_str(group, "seller", where)),
        fee=Money.of(_require_str(group, "shipping_fee", where)),
        free_shipping_threshold=None if threshold_text is None else Money.of(threshold_text),
        charge=FeeCharge.PER_ORDER
        if charge_text is None
        else _enum_member(FeeCharge, charge_text, f"charge in {where}"),
    )


def _pix_rule_from(value: Any, where: str) -> PixDiscountRule:
    rule = _object(value, where, required={"source", "discount_percent"})
    return PixDiscountRule(
        source=_require_str(rule, "source", where),
        discount_percent=_decimal_from(rule, "discount_percent", where),
    )


def _coupon_from(value: Any, where: str) -> Coupon:
    coupon = _object(
        value,
        where,
        required={"code", "source", "discount"},
        optional={
            "seller",
            "minimum",
            "eligible_products",
            "stackable",
            "multi_use",
            "expires_at",
            "verification",
            "eligibility_known",
            "cashback_provider",
        },
    )
    expires_at_text = _optional_str(coupon, "expires_at", where)
    return Coupon(
        code=CouponCode(_require_str(coupon, "code", where)),
        order_group=OrderGroup(_require_str(coupon, "source", where), _optional_str(coupon, "seller", where)),
        discount=_coupon_discount_from(coupon["discount"], where),
        minimum=_coupon_minimum_from(coupon["minimum"], f"{where}.minimum") if "minimum" in coupon else None,
        eligible_products=_eligible_products_from(coupon, where) if "eligible_products" in coupon else None,
        stackable=_optional_tri_state(coupon, "stackable", where),
        multi_use=_optional_bool(coupon, "multi_use", where, default=False),
        expires_at=None if expires_at_text is None else datetime.fromisoformat(expires_at_text),
        verification=_enum_member(
            CouponVerification,
            _optional_str(coupon, "verification", where) or CouponVerification.UNVERIFIED.value,
            f"coupon verification in {where}",
        ),
        eligibility_known=_optional_bool(coupon, "eligibility_known", where, default=True),
        cashback_provider=_optional_str(coupon, "cashback_provider", where),
    )


def _coupon_discount_from(value: Any, where: str) -> CouponDiscount:
    discount_where = f"{where}.discount"
    keys = set(value) if isinstance(value, dict) else None
    if keys == {"percent"} or keys == {"percent", "cap"}:
        cap_text = _require_str(value, "cap", discount_where) if "cap" in value else None
        return PercentOff(
            _decimal_from(value, "percent", discount_where), None if cap_text is None else Money.of(cap_text)
        )
    if keys == {"amount"}:
        return AmountOff(Money.of(_require_str(value, "amount", discount_where)))
    if keys == {"free_shipping"}:
        if value["free_shipping"] is not True:
            raise _FixtureProblem(f"'free_shipping' in {discount_where} must be true")
        return FreeShipping()
    raise _FixtureProblem(
        f"'discount' in {where} needs either 'percent' (with an optional 'cap'), 'amount' or 'free_shipping'"
    )


def _coupon_minimum_from(value: Any, where: str) -> CouponMinimum:
    minimum = _object(value, where, required={"amount", "base"})
    return CouponMinimum(
        amount=Money.of(_require_str(minimum, "amount", where)),
        base=_enum_member(CouponMinimumBase, _require_str(minimum, "base", where), f"minimum base in {where}"),
    )


def _eligible_products_from(coupon: _JsonObject, where: str) -> frozenset[ProductId]:
    products = _str_tuple(coupon, "eligible_products", where)
    if not products:
        raise _FixtureProblem(f"'eligible_products' in {where} cannot be empty")
    return frozenset(ProductId(product) for product in products)


def _reject_conflicting_multi_use(coupons: list[Coupon]) -> None:
    multi_use_by_usage_key: dict[tuple[str, CouponCode], bool] = {}
    for coupon in coupons:
        known_multi_use = multi_use_by_usage_key.setdefault(coupon.usage_key, coupon.multi_use)
        if known_multi_use != coupon.multi_use:
            raise _FixtureProblem(
                f"coupon '{coupon.code.value}' at {coupon.order_group.source} is both single-use and multi-use"
            )


def _coupon_price_base_from(value: Any, where: str) -> CouponPriceBaseRule:
    rule = _object(value, where, required={"source", "base"})
    return CouponPriceBaseRule(
        source=_require_str(rule, "source", where),
        base=_enum_member(CouponPriceBase, _require_str(rule, "base", where), f"coupon price base in {where}"),
    )


def _cashback_rule_from(value: Any, where: str, enabled_by_provider: dict[str, bool]) -> CashbackRule:
    rule = _object(
        value,
        where,
        required={"source", "provider", "kind", "percent"},
        optional={"cap", "minimum", "valid_until", "void_with_outside_coupons"},
    )
    provider = _require_str(rule, "provider", where)
    cap_text = _optional_str(rule, "cap", where)
    minimum_text = _optional_str(rule, "minimum", where)
    valid_until_text = _optional_str(rule, "valid_until", where)
    return CashbackRule(
        source=_require_str(rule, "source", where),
        provider=provider,
        kind=_enum_member(CashbackKind, _require_str(rule, "kind", where), f"cashback kind in {where}"),
        percent=_decimal_from(rule, "percent", where),
        cap=None if cap_text is None else Money.of(cap_text),
        minimum=None if minimum_text is None else Money.of(minimum_text),
        valid_until=None if valid_until_text is None else datetime.fromisoformat(valid_until_text),
        void_with_outside_coupons=_optional_bool(rule, "void_with_outside_coupons", where, default=False),
        provider_enabled=enabled_by_provider.get(provider, True),
    )


def _cashback_provider_switch_from(value: Any, where: str) -> tuple[str, bool]:
    """A provider absent from the switches is enabled (BR-DSC-11)."""
    switch = _object(value, where, required={"provider", "enabled"})
    return _require_str(switch, "provider", where), _require_bool(switch, "enabled", where)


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


def _require_bool(json_object: _JsonObject, key: str, where: str) -> bool:
    value = json_object[key]
    if not isinstance(value, bool):
        raise _FixtureProblem(f"'{key}' in {where} must be true or false")
    return value


def _optional_bool(json_object: _JsonObject, key: str, where: str, default: bool) -> bool:
    value = json_object.get(key, default)
    if not isinstance(value, bool):
        raise _FixtureProblem(f"'{key}' in {where} must be true or false")
    return value


def _optional_tri_state(json_object: _JsonObject, key: str, where: str) -> bool | None:
    value = json_object.get(key)
    if value is not None and not isinstance(value, bool):
        raise _FixtureProblem(f"'{key}' in {where} must be true, false or null")
    return value


def _optional_list(json_object: _JsonObject, key: str, where: str) -> list[Any]:
    return _require_list(json_object, key, where) if key in json_object else []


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
