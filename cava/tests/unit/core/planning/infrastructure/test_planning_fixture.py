import copy
import json
from collections.abc import Callable
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from cava.core.planning.application.commands.create_buy_plan import CreateBuyPlan, ShoppingListLine, UsefulExtraItem
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponMinimum,
    CouponMinimumBase,
    CouponPriceBase,
    CouponPriceBaseRule,
    CouponVerification,
    FreeShipping,
    PercentOff,
)
from cava.core.planning.domain.offer import FeeCharge, OfferId, PixDiscountRule, ShippingBasis, ShippingRule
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
AT = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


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


def test_a_free_shipping_threshold_is_read_into_the_shipping_rule() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["order_groups"][0]["free_shipping_threshold"] = "300.00"

    assert parsed(document).offer_catalog.shipping_rules_for(frozenset({KABUM})) == (
        ShippingRule(KABUM, Money.zero(), Money.of("300.00")),
    )


@pytest.mark.parametrize(
    ("charge", "expected"),
    [("per_order", FeeCharge.PER_ORDER), ("per_item", FeeCharge.PER_ITEM), ("absent", FeeCharge.PER_ORDER)],
)
def test_a_charge_is_read_into_the_shipping_rule_and_defaults_to_per_order(charge: str, expected: FeeCharge) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    if charge != "absent":
        document["order_groups"][0]["charge"] = charge

    [rule] = parsed(document).offer_catalog.shipping_rules_for(frozenset({KABUM}))

    assert (rule.charge, rule.basis) == (expected, ShippingBasis.RULE)


def test_an_unknown_charge_is_rejected() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["order_groups"][0]["charge"] = "per_kilo"

    assert "per_kilo" in rejection_of(document)


def test_a_fixture_arrival_is_never_estimated() -> None:
    [offer] = parsed(PINNED_EXAMPLE).offer_catalog.offers_for(frozenset({RYZEN}))

    assert (offer.expected_arrival, offer.arrival_is_estimated) == (date(2026, 12, 24), False)


@pytest.mark.parametrize("threshold", ["absent", None])
def test_an_absent_or_null_free_shipping_threshold_means_no_threshold(threshold: str | None) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    if threshold != "absent":
        document["order_groups"][0]["free_shipping_threshold"] = threshold

    [rule] = parsed(document).offer_catalog.shipping_rules_for(frozenset({KABUM}))

    assert rule.free_shipping_threshold is None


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


PERCENT_COUPON: dict[str, Any] = {
    "code": "tatu10",
    "source": "Kabum",
    "seller": None,
    "discount": {"percent": "10", "cap": "100.00"},
    "minimum": {"amount": "1500.00", "base": "eligible_items"},
    "eligible_products": ["ryzen-5-7600"],
    "stackable": False,
    "multi_use": False,
    "expires_at": "2026-12-19T23:59:00-03:00",
}

FIXED_COUPON: dict[str, Any] = {"code": "BLACK100", "source": "Kabum", "discount": {"amount": "100.00"}}


def with_coupons(*coupons: dict[str, Any]) -> dict[str, Any]:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["coupons"] = [copy.deepcopy(coupon) for coupon in coupons]
    return document


def test_a_percent_coupon_with_every_term_is_read() -> None:
    catalog = parsed(with_coupons(PERCENT_COUPON)).coupon_catalog

    assert catalog.coupons_for(frozenset({KABUM}), AT) == (
        Coupon(
            code=CouponCode("TATU10"),
            order_group=KABUM,
            discount=PercentOff(Decimal("10"), cap=Money.of("100.00")),
            minimum=CouponMinimum(Money.of("1500.00"), CouponMinimumBase.ELIGIBLE_ITEMS),
            eligible_products=frozenset({RYZEN}),
            stackable=False,
            multi_use=False,
            expires_at=datetime(2026, 12, 19, 23, 59, tzinfo=BUSINESS_TIME_ZONE),
        ),
    )


def test_a_fixed_coupon_takes_the_defaults_of_its_absent_terms() -> None:
    [coupon] = parsed(with_coupons(FIXED_COUPON)).coupon_catalog.coupons_for(frozenset({KABUM}), AT)

    assert coupon == Coupon(CouponCode("BLACK100"), KABUM, AmountOff(Money.of("100.00")))
    assert (coupon.minimum, coupon.eligible_products, coupon.stackable, coupon.multi_use, coupon.expires_at) == (
        None,
        None,
        None,
        False,
        None,
    )


def test_a_free_shipping_coupon_is_read() -> None:
    document = with_coupons(
        FIXED_COUPON
        | {
            "code": "FRETEGRATIS",
            "discount": {"free_shipping": True},
            "minimum": {"amount": "1000.00", "base": "whole_order"},
            "stackable": True,
            "verification": "verified",
            "eligibility_known": True,
        }
    )

    [coupon] = parsed(document).coupon_catalog.coupons_for(frozenset({KABUM}), AT)

    assert coupon == Coupon(
        CouponCode("FRETEGRATIS"),
        KABUM,
        FreeShipping(),
        minimum=CouponMinimum(Money.of("1000.00"), CouponMinimumBase.WHOLE_ORDER),
        stackable=True,
        verification=CouponVerification.VERIFIED,
    )


@pytest.mark.parametrize(
    ("verification", "expected"),
    [
        ("verified", CouponVerification.VERIFIED),
        ("failed", CouponVerification.FAILED),
        ("unverified", CouponVerification.UNVERIFIED),
        ("absent", CouponVerification.UNVERIFIED),
        (None, CouponVerification.UNVERIFIED),
    ],
)
def test_coupon_verification_is_read_and_defaults_to_unverified(
    verification: str | None, expected: CouponVerification
) -> None:
    terms = {} if verification == "absent" else {"verification": verification}

    [coupon] = parsed(with_coupons(FIXED_COUPON | terms)).coupon_catalog.coupons_for(frozenset({KABUM}), AT)

    assert coupon.verification is expected


@pytest.mark.parametrize(("terms", "expected"), [({"eligibility_known": False}, False), ({}, True)])
def test_eligibility_known_is_read_and_defaults_to_true(terms: dict[str, Any], expected: bool) -> None:
    [coupon] = parsed(with_coupons(FIXED_COUPON | terms)).coupon_catalog.coupons_for(frozenset({KABUM}), AT)

    assert coupon.eligibility_known is expected


def test_a_null_stackable_is_unknown() -> None:
    [coupon] = parsed(with_coupons(FIXED_COUPON | {"stackable": None})).coupon_catalog.coupons_for(
        frozenset({KABUM}), AT
    )

    assert coupon.stackable is None
    assert not coupon.is_stackable


def test_a_seller_coupon_belongs_to_the_seller_order_group() -> None:
    document = with_coupons(FIXED_COUPON | {"source": "Mercado Livre", "seller": "Loja A", "multi_use": True})

    [coupon] = parsed(document).coupon_catalog.coupons_for(frozenset({OrderGroup("Mercado Livre", "Loja A")}), AT)

    assert (coupon.order_group, coupon.multi_use) == (OrderGroup("Mercado Livre", "Loja A"), True)


def test_coupon_price_bases_are_read() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["coupon_price_bases"] = [
        {"source": "Kabum", "base": "card_price"},
        {"source": "Pichau", "base": "pix_price"},
    ]

    catalog = parsed(document).coupon_catalog

    assert catalog.coupon_price_bases_for(frozenset({"Kabum", "Pichau"})) == (
        CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE),
        CouponPriceBaseRule("Pichau", CouponPriceBase.PIX_PRICE),
    )


def test_absent_coupon_keys_mean_an_empty_coupon_catalog() -> None:
    catalog = parsed(PINNED_EXAMPLE).coupon_catalog

    assert catalog.coupons_for(frozenset({KABUM}), AT) == ()
    assert catalog.coupon_price_bases_for(frozenset({"Kabum"})) == ()


def test_a_coupon_cashback_provider_is_read() -> None:
    [coupon] = parsed(with_coupons(FIXED_COUPON | {"cashback_provider": "Méliuz"})).coupon_catalog.coupons_for(
        frozenset({KABUM}), AT
    )

    assert coupon.cashback_provider == "Méliuz"


@pytest.mark.parametrize("terms", [{}, {"cashback_provider": None}])
def test_a_coupon_without_a_cashback_provider_comes_from_outside_any_portal(terms: dict[str, Any]) -> None:
    [coupon] = parsed(with_coupons(FIXED_COUPON | terms)).coupon_catalog.coupons_for(frozenset({KABUM}), AT)

    assert coupon.cashback_provider is None


MELIUZ_RULE: dict[str, Any] = {
    "source": "Kabum",
    "provider": "Méliuz",
    "kind": "portal",
    "percent": "3",
    "cap": "50.00",
    "minimum": "500.00",
    "valid_until": "2026-12-31T23:59:00-03:00",
    "void_with_outside_coupons": True,
}

KABUM_PROGRAM_RULE: dict[str, Any] = {"source": "Kabum", "provider": "Kabum", "kind": "source_program", "percent": "1"}


def with_cashback(*rules: dict[str, Any], providers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["cashback_rules"] = [copy.deepcopy(rule) for rule in rules]
    if providers is not None:
        document["cashback_providers"] = providers
    return document


def test_a_cashback_rule_with_every_term_is_read() -> None:
    catalog = parsed(with_cashback(MELIUZ_RULE)).cashback_catalog

    assert catalog.cashback_rules_for(frozenset({"Kabum"})) == (
        CashbackRule(
            source="Kabum",
            provider="Méliuz",
            kind=CashbackKind.PORTAL,
            percent=Decimal("3"),
            cap=Money.of("50.00"),
            minimum=Money.of("500.00"),
            valid_until=datetime(2026, 12, 31, 23, 59, tzinfo=BUSINESS_TIME_ZONE),
            void_with_outside_coupons=True,
            provider_enabled=True,
        ),
    )


def test_a_cashback_rule_takes_the_defaults_of_its_absent_terms() -> None:
    [rule] = parsed(with_cashback(KABUM_PROGRAM_RULE)).cashback_catalog.cashback_rules_for(frozenset({"Kabum"}))

    assert rule == CashbackRule("Kabum", "Kabum", CashbackKind.SOURCE_PROGRAM, Decimal("1"))
    assert (rule.cap, rule.minimum, rule.valid_until, rule.void_with_outside_coupons, rule.provider_enabled) == (
        None,
        None,
        None,
        False,
        True,
    )


def test_a_switched_off_provider_disables_its_rules_and_others_stay_enabled() -> None:
    document = with_cashback(
        MELIUZ_RULE,
        MELIUZ_RULE | {"source": "Pichau"},
        KABUM_PROGRAM_RULE,
        providers=[{"provider": "Méliuz", "enabled": False}, {"provider": "Cuponomia", "enabled": True}],
    )

    rules = parsed(document).cashback_catalog.cashback_rules_for(frozenset({"Kabum", "Pichau"}))

    assert [(rule.source, rule.provider, rule.provider_enabled) for rule in rules] == [
        ("Kabum", "Méliuz", False),
        ("Pichau", "Méliuz", False),
        ("Kabum", "Kabum", True),
    ]


def test_absent_cashback_keys_mean_an_empty_cashback_catalog() -> None:
    assert parsed(PINNED_EXAMPLE).cashback_catalog.cashback_rules_for(frozenset({"Kabum"})) == ()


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
COUPON = ("coupons", 0)
PRICE_BASE = ("coupon_price_bases", 0)


def with_pix_rule(mutation: Mutation | None = None) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["pix_rules"] = [{"source": "Kabum", "discount_percent": "10"}]
        if mutation is not None:
            mutation(document)

    return mutate


def with_coupon(mutation: Mutation | None = None) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["coupons"] = [copy.deepcopy(PERCENT_COUPON)]
        if mutation is not None:
            mutation(document)

    return mutate


def with_price_base(mutation: Mutation | None = None) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["coupon_price_bases"] = [{"source": "Kabum", "base": "card_price"}]
        if mutation is not None:
            mutation(document)

    return mutate


def with_mercado_livre_meli50(multi_use_of_loja_b: bool) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["coupons"] = [
            FIXED_COUPON | {"code": "MELI50", "source": "Mercado Livre", "seller": "Loja A"},
            FIXED_COUPON
            | {"code": "MELI50", "source": "Mercado Livre", "seller": "Loja B", "multi_use": multi_use_of_loja_b},
        ]

    return mutate


DISCOUNT_SHAPE = "'discount' in coupons[0] needs either 'percent' (with an optional 'cap'), 'amount' or 'free_shipping'"


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        (with_coupon(setting(COUPON, "discount", {"percent": "10", "amount": "5.00"})), DISCOUNT_SHAPE),
        (with_coupon(setting(COUPON, "discount", {"amount": "5.00", "cap": "1.00"})), DISCOUNT_SHAPE),
        (with_coupon(setting(COUPON, "discount", {})), DISCOUNT_SHAPE),
        (with_coupon(setting(COUPON, "discount", "10%")), DISCOUNT_SHAPE),
        (with_coupon(setting(COUPON, "discount", {"free_shipping": True, "amount": "5.00"})), DISCOUNT_SHAPE),
        (
            with_coupon(setting(COUPON, "discount", {"free_shipping": False})),
            "'free_shipping' in coupons[0].discount must be true",
        ),
        (
            with_coupon(setting(COUPON, "discount", {"free_shipping": "yes"})),
            "'free_shipping' in coupons[0].discount must be true",
        ),
        (
            with_coupon(setting(COUPON, "verification", "expired")),
            "unknown coupon verification in coupons[0]: 'expired'",
        ),
        (with_coupon(setting(COUPON, "verification", True)), "'verification' in coupons[0] must be a string or null"),
        (
            with_coupon(setting(COUPON, "eligibility_known", "no")),
            "'eligibility_known' in coupons[0] must be true or false",
        ),
        (
            with_coupon(setting(COUPON, "discount", {"percent": 10})),
            "'percent' in coupons[0].discount must be a decimal string",
        ),
        (with_coupon(setting(COUPON, "discount", {"percent": "100"})), "between 0 and 100 percent"),
        (with_coupon(setting(COUPON, "minimum", {"amount": "1500.00"})), "missing key 'base' in coupons[0].minimum"),
        (
            with_coupon(setting(COUPON, "minimum", {"amount": "1500.00", "base": "cart"})),
            "unknown minimum base in coupons[0].minimum: 'cart'",
        ),
        (with_coupon(setting(COUPON, "eligible_products", [])), "'eligible_products' in coupons[0] cannot be empty"),
        (with_coupon(setting(COUPON, "stackable", "no")), "'stackable' in coupons[0] must be true, false or null"),
        (with_coupon(setting(COUPON, "multi_use", None)), "'multi_use' in coupons[0] must be true or false"),
        (with_coupon(setting(COUPON, "expires_at", "2026-12-19T23:59:00")), "naive"),
        (with_coupon(setting(COUPON, "code", "TATU 10")), "cannot contain whitespace"),
        (with_coupon(without(COUPON, "discount")), "missing key 'discount' in coupons[0]"),
        (with_coupon(setting(COUPON, "category", "ssd")), "unknown key 'category' in coupons[0]"),
        (with_coupon(appending("coupons", 0)), "duplicate coupon 'TATU10 at Kabum'"),
        (
            with_mercado_livre_meli50(multi_use_of_loja_b=True),
            "coupon 'MELI50' at Mercado Livre is both single-use and multi-use",
        ),
        (setting((), "coupons", {}), "'coupons' in the document must be a list"),
        (
            with_price_base(setting(PRICE_BASE, "base", "boleto_price")),
            "unknown coupon price base in coupon_price_bases[0]: 'boleto_price'",
        ),
        (with_price_base(without(PRICE_BASE, "base")), "missing key 'base' in coupon_price_bases[0]"),
        (with_price_base(appending("coupon_price_bases", 0)), "duplicate coupon price base source 'Kabum'"),
    ],
)
def test_malformed_coupons_are_rejected(mutation: Mutation, expected_reason: str) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    mutation(document)

    assert expected_reason in rejection_of(document)


def test_one_single_use_code_at_several_sellers_is_accepted() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    with_mercado_livre_meli50(multi_use_of_loja_b=False)(document)

    sellers = frozenset({OrderGroup("Mercado Livre", "Loja A"), OrderGroup("Mercado Livre", "Loja B")})
    assert len(parsed(document).coupon_catalog.coupons_for(sellers, AT)) == 2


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
        (setting(OFFER, "condition", "broken"), "unknown condition in offers[0]: 'broken'"),
        (
            setting(OFFER, "unit_prices", {"boleto": "1.00"}),
            "unknown payment method in offers[0].unit_prices: 'boleto'",
        ),
        (setting(OFFER, "unit_prices", {"card": 1049}), "'card' in offers[0].unit_prices must be a decimal string"),
        (setting(OFFER, "unit_prices", {"card": "mil"}), '"mil" is not a decimal amount'),
        (setting(OFFER, "unit_prices", {"card": "0.00"}), "non-positive card price"),
        (setting(OFFER, "unit_prices", {}), "has no price"),
        (setting(("order_groups", 0), "shipping_fee", "-1.00"), "cannot be negative"),
        (
            setting(("order_groups", 0), "free_shipping_threshold", 300),
            "'free_shipping_threshold' in order_groups[0] must be a string or null",
        ),
        (setting(("order_groups", 0), "free_shipping_threshold", "0.00"), "must be positive"),
        (setting(("order_groups", 0), "free_shipping_threshold", "trezentos"), '"trezentos" is not a decimal amount'),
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


CASHBACK_RULE = ("cashback_rules", 0)
CASHBACK_PROVIDER = ("cashback_providers", 0)


def with_cashback_rule(mutation: Mutation | None = None) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["cashback_rules"] = [copy.deepcopy(MELIUZ_RULE)]
        if mutation is not None:
            mutation(document)

    return mutate


def with_cashback_provider(mutation: Mutation | None = None) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["cashback_providers"] = [{"provider": "Méliuz", "enabled": False}]
        if mutation is not None:
            mutation(document)

    return mutate


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        (
            with_cashback_rule(setting(CASHBACK_RULE, "kind", "bank")),
            "unknown cashback kind in cashback_rules[0]: 'bank'",
        ),
        (
            with_cashback_rule(setting(CASHBACK_RULE, "category", "ssd")),
            "unknown key 'category' in cashback_rules[0]",
        ),
        (with_cashback_rule(without(CASHBACK_RULE, "percent")), "missing key 'percent' in cashback_rules[0]"),
        (with_cashback_rule(without(CASHBACK_RULE, "provider")), "missing key 'provider' in cashback_rules[0]"),
        (
            with_cashback_rule(setting(CASHBACK_RULE, "percent", 3)),
            "'percent' in cashback_rules[0] must be a decimal string",
        ),
        (with_cashback_rule(setting(CASHBACK_RULE, "percent", "100")), "between 0 and 100 percent"),
        (with_cashback_rule(setting(CASHBACK_RULE, "cap", "0.00")), "must be positive"),
        (with_cashback_rule(setting(CASHBACK_RULE, "valid_until", "2026-12-31T23:59:00")), "naive"),
        (
            with_cashback_rule(setting(CASHBACK_RULE, "void_with_outside_coupons", "yes")),
            "'void_with_outside_coupons' in cashback_rules[0] must be true or false",
        ),
        (with_cashback_rule(appending("cashback_rules", 0)), "duplicate cashback rule 'Méliuz at Kabum'"),
        (setting((), "cashback_rules", {}), "'cashback_rules' in the document must be a list"),
        (
            with_cashback_provider(appending("cashback_providers", 0)),
            "duplicate cashback provider 'Méliuz'",
        ),
        (
            with_cashback_provider(setting(CASHBACK_PROVIDER, "enabled", "no")),
            "'enabled' in cashback_providers[0] must be true or false",
        ),
        (
            with_cashback_provider(without(CASHBACK_PROVIDER, "enabled")),
            "missing key 'enabled' in cashback_providers[0]",
        ),
        (
            with_cashback_provider(setting(CASHBACK_PROVIDER, "since", "2026-12-01")),
            "unknown key 'since' in cashback_providers[0]",
        ),
        (with_coupon(setting(COUPON, "cashback_provider", 1)), "'cashback_provider' in coupons[0] must be a string"),
        (with_coupon(setting(COUPON, "cashback_provider", " ")), "has a blank cashback provider"),
    ],
)
def test_malformed_cashback_input_is_rejected(mutation: Mutation, expected_reason: str) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    mutation(document)

    assert expected_reason in rejection_of(document)


SHOPPING_LIST = ("shopping_list",)
USEFUL_EXTRA = ("shopping_list", "useful_extras", 0)


def with_useful_extra(mutation: Mutation | None = None) -> Mutation:
    def mutate(document: dict[str, Any]) -> None:
        document["shopping_list"]["useful_extras"] = [{"label": "Pasta térmica", "accepted_products": ["pasta"]}]
        if mutation is not None:
            mutation(document)

    return mutate


def test_extra_units_caps_and_useful_extras_are_read() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    with_useful_extra(setting(LINE, "extra_units_cap", 0))(document)

    command = parsed(document).create_buy_plan

    assert command.lines[0].extra_units_cap == 0
    assert command.useful_extras == (UsefulExtraItem("Pasta térmica", ("pasta",)),)


def test_a_document_without_the_extras_keys_still_loads_with_the_defaults() -> None:
    command = parsed(PINNED_EXAMPLE).create_buy_plan

    assert command.lines[0].extra_units_cap == 1
    assert command.useful_extras == ()


def test_the_business_rules_of_extras_are_left_to_the_handler() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    with_useful_extra(setting(USEFUL_EXTRA, "label", ""))(document)
    setting(LINE, "extra_units_cap", -1)(document)

    command = parsed(document).create_buy_plan

    assert command.lines[0].extra_units_cap == -1
    assert command.useful_extras == (UsefulExtraItem("", ("pasta",)),)


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        *(
            (
                setting(LINE, "extra_units_cap", value),
                "'extra_units_cap' in shopping_list.lines[0] must be an integer",
            )
            for value in ("1", 1.5, True, None)
        ),
        (setting(SHOPPING_LIST, "useful_extras", {}), "'useful_extras' in shopping_list must be a list"),
        (
            setting(SHOPPING_LIST, "useful_extras", ["pasta"]),
            "shopping_list.useful_extras[0] must be an object",
        ),
        (
            with_useful_extra(setting(USEFUL_EXTRA, "quantity", 1)),
            "unknown key 'quantity' in shopping_list.useful_extras[0]",
        ),
        (
            with_useful_extra(without(USEFUL_EXTRA, "label")),
            "missing key 'label' in shopping_list.useful_extras[0]",
        ),
        (
            with_useful_extra(without(USEFUL_EXTRA, "accepted_products")),
            "missing key 'accepted_products' in shopping_list.useful_extras[0]",
        ),
        (
            with_useful_extra(setting(USEFUL_EXTRA, "accepted_products", "pasta")),
            "'accepted_products' in shopping_list.useful_extras[0] must be a list",
        ),
        (
            with_useful_extra(setting(USEFUL_EXTRA, "label", 7)),
            "'label' in shopping_list.useful_extras[0] must be a string",
        ),
    ],
)
def test_malformed_extras_are_rejected(mutation: Mutation, expected_reason: str) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    mutation(document)

    assert expected_reason in rejection_of(document)


@pytest.mark.parametrize("condition", list(Condition))
def test_every_condition_is_read(condition: Condition) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    setting(OFFER, "condition", condition.value)(document)

    [offer] = parsed(document).offer_catalog.offers_for(frozenset({RYZEN}))

    assert offer.condition is condition


@pytest.mark.parametrize("include_stale", [True, False])
def test_include_stale_is_read_into_the_command(include_stale: bool) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["include_stale"] = include_stale

    assert parsed(document).create_buy_plan.include_stale is include_stale


def test_failing_sources_are_read_into_the_offer_catalog() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["failing_sources"] = ["Pichau", "Mercado Livre"]

    catalog = parsed(document).offer_catalog

    assert catalog.failing_sources_for(frozenset({"Kabum", "Pichau"})) == {"Pichau"}


def test_a_document_without_the_staleness_keys_still_loads_with_the_defaults() -> None:
    fixture = parsed(PINNED_EXAMPLE)

    assert fixture.create_buy_plan.include_stale is False
    assert fixture.offer_catalog.failing_sources_for(frozenset({"Kabum"})) == frozenset()


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        *(
            (setting((), "include_stale", value), "'include_stale' in the document must be true or false")
            for value in ("yes", 1, None)
        ),
        (setting(SHOPPING_LIST, "include_stale", True), "unknown key 'include_stale' in shopping_list"),
        (setting((), "failing_sources", "Pichau"), "'failing_sources' in the document must be a list"),
        (setting((), "failing_sources", [7]), "'failing_sources' in the document must be a list"),
        (setting((), "failing_sources", ["Pichau", " "]), "'failing_sources' in the document has a blank source"),
        (setting((), "failing_sources", ["Pichau", "Pichau"]), "duplicate failing source 'Pichau'"),
    ],
)
def test_malformed_staleness_input_is_rejected(mutation: Mutation, expected_reason: str) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    mutation(document)

    assert expected_reason in rejection_of(document)


@pytest.mark.parametrize("mode", ["purchase", "quote"])
def test_a_deadline_is_read_into_the_command(mode: str) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["shopping_list"] |= {"mode": mode, "deadline": "2027-01-15"}

    assert parsed(document).create_buy_plan.deadline == date(2027, 1, 15)


def test_an_absent_or_null_deadline_means_no_deadline() -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    document["shopping_list"]["deadline"] = None

    assert parsed(PINNED_EXAMPLE).create_buy_plan.deadline is None
    assert parsed(document).create_buy_plan.deadline is None


@pytest.mark.parametrize(
    ("mutation", "expected_reason"),
    [
        (setting(SHOPPING_LIST, "deadline", "15/01/2027"), "15/01/2027"),
        (setting(SHOPPING_LIST, "deadline", "2027-02-30"), "day"),
        (setting(SHOPPING_LIST, "deadline", ""), "''"),
        (setting(SHOPPING_LIST, "deadline", "2027-01-15T10:00:00-03:00"), "2027-01-15T10:00:00-03:00"),
        (setting(SHOPPING_LIST, "deadline", 20270115), "'deadline' in shopping_list"),
        (setting(SHOPPING_LIST, "deadline", ["2027-01-15"]), "'deadline' in shopping_list"),
        (setting((), "deadline", "2027-01-15"), "unknown key 'deadline' in the document"),
    ],
)
def test_a_malformed_deadline_is_rejected(mutation: Mutation, expected_reason: str) -> None:
    document = copy.deepcopy(PINNED_EXAMPLE)
    mutation(document)

    assert expected_reason in rejection_of(document)
