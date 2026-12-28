from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponPriceBase,
    CouponPriceBaseRule,
    CouponVerification,
)
from cava.core.planning.domain.offer import FeeCharge, Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.plan_problem import (
    MissingShippingRules,
    PlanProblem,
    UnfulfillableLine,
    UnfulfillableReason,
)
from cava.core.planning.domain.shopping_list import Line, LineRejection, UsefulExtra
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

PLANNED_AT = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
ML_XYZ = OrderGroup("Mercado Livre", "XYZ")


def a_line(line_number: int, label: str, *products: str) -> Line:
    return Line(line_number, label, Quantity(1), tuple(ProductId(product) for product in products), False, ())


def an_offer(
    offer_id: str,
    product: str,
    group: OrderGroup,
    *,
    stock: int | None = None,
    condition: Condition = Condition.NEW,
    seen_at: datetime = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE),
    expected_arrival: date | None = None,
) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=condition,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("100.00")}),
        stock=stock,
        per_customer_limit=None,
        seen_at=seen_at,
        expected_arrival=expected_arrival,
    )


def free_shipping(*groups: OrderGroup) -> tuple[ShippingRule, ...]:
    return tuple(ShippingRule(group, Money.zero()) for group in groups)


def built(lines: list[Line], offers: list[Offer], rules: tuple[ShippingRule, ...]) -> PlanProblem:
    match PlanProblem.build(lines, offers, rules, planned_at=PLANNED_AT):
        case Ok(problem):
            return problem
        case Err(rejected):
            pytest.fail(f"unexpected rejection: {rejected.message}")


ONLY_STALE = UnfulfillableReason.ONLY_STALE_OFFERS
ONLY_UNDATED = UnfulfillableReason.ONLY_UNDATED_OFFERS
NO_OFFERS = UnfulfillableReason.NO_OFFERS
INSUFFICIENT_STOCK = UnfulfillableReason.INSUFFICIENT_STOCK


def left_out(line: Line, reason: UnfulfillableReason, available_units: int | None = None) -> UnfulfillableLine:
    return UnfulfillableLine(line.line_number, line.label, line.quantity, reason, line.refs, available_units)


def test_lines_without_any_candidate_offer_are_unfulfillable_in_line_order() -> None:
    ryzen, ssd, cabo = a_line(1, "Ryzen", "ryzen"), a_line(2, "SSD", "ssd"), a_line(3, "Cabo", "cabo")

    problem = built([ryzen, ssd, cabo], [an_offer("kabum-ssd", "ssd", KABUM)], free_shipping(KABUM))

    assert problem.unfulfillable_lines == (left_out(ryzen, NO_OFFERS), left_out(cabo, NO_OFFERS))
    assert problem.lines == (ssd,)


def test_a_line_whose_only_offer_has_zero_stock_has_no_offers() -> None:
    line = a_line(1, "SSD", "ssd")

    problem = built([line], [an_offer("kabum-ssd", "ssd", KABUM, stock=0)], ())

    assert problem.unfulfillable_lines == (left_out(line, NO_OFFERS),)
    assert (problem.lines, problem.offers) == ((), ())


def test_a_used_offer_is_not_a_candidate_for_a_new_only_line() -> None:
    line = a_line(1, "SSD", "ssd")

    problem = built([line], [an_offer("kabum-ssd", "ssd", KABUM, condition=Condition.USED)], free_shipping(KABUM))

    assert problem.unfulfillable_lines == (left_out(line, NO_OFFERS),)
    assert problem.offers == ()


def test_an_unfulfillable_line_does_not_hide_the_missing_shipping_rule_of_another_line() -> None:
    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd"), a_line(2, "Cabo", "cabo")],
        [an_offer("kabum-ssd", "ssd", KABUM)],
        (),
        planned_at=PLANNED_AT,
    )

    assert result == Err(MissingShippingRules((KABUM,)))


def test_missing_shipping_rules_are_reported_only_for_groups_of_candidate_offers_sorted() -> None:
    offers = [
        an_offer("pichau-ssd", "ssd", PICHAU),
        an_offer("xyz-ssd", "ssd", ML_XYZ),
        an_offer("kabum-ssd", "ssd", KABUM),
        an_offer("other-cabo", "cabo", OrderGroup("Terabyte")),
    ]

    result = PlanProblem.build([a_line(1, "SSD", "ssd")], offers, free_shipping(KABUM), planned_at=PLANNED_AT)

    assert result == Err(MissingShippingRules((ML_XYZ, PICHAU)))
    assert isinstance(result, Err)
    assert result.error.message == "no shipping fee for: Mercado Livre \u00b7 XYZ, Pichau"


def test_problem_keeps_only_candidate_offers_and_sorts_them_per_line() -> None:
    ssd_line = a_line(1, "SSD", "ssd", "ssd-pro")
    offers = [
        an_offer("pichau-ssd", "ssd", PICHAU),
        an_offer("kabum-ssd-pro", "ssd-pro", KABUM),
        an_offer("kabum-gpu", "gpu", KABUM),
        an_offer("kabum-ssd-sold-out", "ssd", KABUM, stock=0),
    ]

    problem = built([ssd_line], offers, free_shipping(KABUM, PICHAU, ML_XYZ))

    assert [offer.offer_id.value for offer in problem.offers] == ["pichau-ssd", "kabum-ssd-pro"]
    assert [offer.offer_id.value for offer in problem.candidate_offers_for(ssd_line)] == [
        "kabum-ssd-pro",
        "pichau-ssd",
    ]
    assert problem.order_groups() == (KABUM, PICHAU)
    assert problem.offer(OfferId("pichau-ssd")).order_group == PICHAU
    with pytest.raises(KeyError):
        problem.offer(OfferId("kabum-gpu"))


def test_shipping_rule_lookup_keeps_the_free_shipping_threshold() -> None:
    kabum_rule = ShippingRule(KABUM, Money.of("25.00"), Money.of("300.00"))
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], (kabum_rule,))

    assert problem.shipping_rules == (kabum_rule,)
    assert problem.shipping_rule_for(KABUM) == kabum_rule
    with pytest.raises(KeyError):
        problem.shipping_rule_for(PICHAU)


@pytest.mark.parametrize(("items_subtotal", "expected_shipping"), [("299.99", "25.00"), ("300.00", "0.00")])
def test_shipping_for_applies_the_group_free_shipping_threshold(items_subtotal: str, expected_shipping: str) -> None:
    rules = (ShippingRule(KABUM, Money.of("25.00"), Money.of("300.00")),)
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], rules)

    assert problem.shipping_for(KABUM, Money.of(items_subtotal), 1) == Money.of(expected_shipping)


@pytest.mark.parametrize(
    ("items_subtotal", "expected_shipping"), [("299.99", "30.00"), ("300.00", "0.00"), ("500.00", "0.00")]
)
def test_shipping_for_multiplies_a_per_item_fee_by_the_order_units(items_subtotal: str, expected_shipping: str) -> None:
    rules = (ShippingRule(KABUM, Money.of("10.00"), Money.of("300.00"), FeeCharge.PER_ITEM),)
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], rules)

    assert problem.shipping_for(KABUM, Money.of(items_subtotal), 3) == Money.of(expected_shipping)


def test_shipping_for_an_order_group_without_a_rule_is_a_key_error() -> None:
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], free_shipping(KABUM))

    with pytest.raises(KeyError):
        problem.shipping_for(ML_XYZ, Money.of("100.00"), 1)


def test_pix_rules_price_only_the_offers_of_their_source() -> None:
    terabyte = OrderGroup("Terabyte")
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("terabyte-ssd", "ssd", terabyte)]

    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd")],
        offers,
        free_shipping(KABUM, terabyte),
        [PixDiscountRule("Kabum", Decimal("10"))],
        planned_at=PLANNED_AT,
    )

    assert isinstance(result, Ok)
    problem = result.value
    assert problem.offer(OfferId("kabum-ssd")).unit_price_for(PaymentMethod.PIX) == Money.of("90.00")
    assert problem.offer(OfferId("terabyte-ssd")).unit_price_for(PaymentMethod.PIX) is None


def test_a_marketplace_source_rule_prices_its_sellers_offers() -> None:
    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd")],
        [an_offer("xyz-ssd", "ssd", ML_XYZ)],
        free_shipping(ML_XYZ),
        [PixDiscountRule("Mercado Livre", Decimal("5"))],
        planned_at=PLANNED_AT,
    )

    assert isinstance(result, Ok)
    assert result.value.offer(OfferId("xyz-ssd")).unit_price_for(PaymentMethod.PIX) == Money.of("95.00")


def test_two_pix_rules_for_one_source_are_a_programming_error() -> None:
    rules = [PixDiscountRule("Kabum", Decimal("10")), PixDiscountRule("Kabum", Decimal("5"))]

    with pytest.raises(ValueError, match="two PIX rules for Kabum"):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [an_offer("kabum-ssd", "ssd", KABUM)],
            free_shipping(KABUM),
            rules,
            planned_at=PLANNED_AT,
        )


def test_without_pix_rules_offers_keep_their_listed_prices() -> None:
    offer = an_offer("kabum-ssd", "ssd", KABUM)

    problem = built([a_line(1, "SSD", "ssd")], [offer], free_shipping(KABUM))

    assert problem.offers == (offer,)


CARD = PaymentMethod.CARD
PIX = PaymentMethod.PIX


def a_coupon(
    code: str,
    group: OrderGroup = KABUM,
    *,
    eligible: tuple[str, ...] | None = None,
    multi_use: bool = False,
    expires_at: datetime | None = None,
    verification: CouponVerification = CouponVerification.UNVERIFIED,
    eligibility_known: bool = True,
) -> Coupon:
    return Coupon(
        CouponCode(code),
        group,
        AmountOff(Money.of("50.00")),
        eligible_products=None if eligible is None else frozenset(ProductId(product) for product in eligible),
        multi_use=multi_use,
        expires_at=expires_at,
        verification=verification,
        eligibility_known=eligibility_known,
    )


def a_priced_offer(offer_id: str, group: OrderGroup, prices: dict[PaymentMethod, str]) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId("ssd"),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({method: Money.of(price) for method, price in prices.items()}),
        stock=None,
        per_customer_limit=None,
        seen_at=PLANNED_AT,
        expected_arrival=None,
    )


def built_with_coupons(
    offers: list[Offer],
    coupons: list[Coupon],
    price_bases: list[CouponPriceBaseRule] | None = None,
) -> PlanProblem:
    groups = sorted({offer.order_group for offer in offers}, key=lambda group: group.sort_key)
    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd")],
        offers,
        free_shipping(*groups),
        coupons=coupons,
        coupon_price_bases=price_bases or [],
        planned_at=PLANNED_AT,
    )
    assert isinstance(result, Ok)
    return result.value


def test_an_expired_coupon_is_dropped() -> None:
    natal = a_coupon("NATAL50", expires_at=datetime(2026, 12, 19, 23, 59, tzinfo=BUSINESS_TIME_ZONE))
    tatu = a_coupon("TATU10", expires_at=PLANNED_AT)

    problem = built_with_coupons([an_offer("kabum-ssd", "ssd", KABUM)], [natal, tatu])

    assert problem.coupons == (tatu,)


def test_a_coupon_of_a_group_without_candidate_offers_is_dropped() -> None:
    problem = built_with_coupons([an_offer("kabum-ssd", "ssd", KABUM)], [a_coupon("PICHAU10", PICHAU)])

    assert problem.coupons == ()


def test_a_coupon_whose_eligible_products_have_no_candidate_in_its_group_is_dropped() -> None:
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("pichau-cabo", "cabo", PICHAU)]
    cabo_only = a_coupon("CABO50", eligible=("cabo",))
    ssd_only = a_coupon("SSD50", eligible=("ssd", "nvme"))

    problem = built_with_coupons(offers, [cabo_only, ssd_only])

    assert problem.coupons == (ssd_only,)


def test_coupons_are_sorted_by_group_and_code_and_looked_up_per_group() -> None:
    offers = [an_offer("pichau-ssd", "ssd", PICHAU), an_offer("kabum-ssd", "ssd", KABUM)]
    pichau = a_coupon("AAA", PICHAU)
    kabum_tatu = a_coupon("TATU10")
    kabum_black = a_coupon("BLACK100")

    problem = built_with_coupons(offers, [pichau, kabum_tatu, kabum_black])

    assert problem.coupons == (kabum_black, kabum_tatu, pichau)
    assert problem.coupons_for(KABUM) == (kabum_black, kabum_tatu)
    assert problem.coupon(PICHAU, CouponCode("aaa")) == pichau
    with pytest.raises(KeyError):
        problem.coupon(PICHAU, CouponCode("TATU10"))


def test_only_the_price_bases_of_sources_in_the_problem_are_kept() -> None:
    kabum_rule = CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE)
    terabyte_rule = CouponPriceBaseRule("Terabyte", CouponPriceBase.CARD_PRICE)

    problem = built_with_coupons([an_offer("kabum-ssd", "ssd", KABUM)], [], [kabum_rule, terabyte_rule])

    assert problem.coupon_price_bases == (kabum_rule,)
    assert problem.coupon_price_base_for("Kabum") is CouponPriceBase.CARD_PRICE
    assert problem.coupon_price_base_for("Pichau") is CouponPriceBase.PIX_PRICE


def test_without_coupon_arguments_the_problem_has_no_coupons() -> None:
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], free_shipping(KABUM))

    assert problem.coupons == ()
    assert problem.coupon_price_bases == ()


@pytest.mark.parametrize(
    ("coupons", "price_bases", "message"),
    [
        ([a_coupon("TATU10"), a_coupon("tatu10")], [], "two coupons TATU10 at Kabum"),
        (
            [
                a_coupon("MELI50", OrderGroup("Mercado Livre", "Loja A")),
                a_coupon("MELI50", OrderGroup("Mercado Livre", "Loja B"), multi_use=True),
            ],
            [],
            "coupon MELI50 at Mercado Livre is both single-use and multi-use",
        ),
        (
            [],
            [
                CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE),
                CouponPriceBaseRule("Kabum", CouponPriceBase.PIX_PRICE),
            ],
            "two coupon price bases for Kabum",
        ),
    ],
)
def test_inconsistent_coupon_input_is_a_programming_error(
    coupons: list[Coupon], price_bases: list[CouponPriceBaseRule], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [an_offer("kabum-ssd", "ssd", KABUM)],
            free_shipping(KABUM),
            coupons=coupons,
            coupon_price_bases=price_bases,
            planned_at=PLANNED_AT,
        )


def test_the_planning_instant_cannot_be_naive() -> None:
    with pytest.raises(ValueError, match="naive"):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [an_offer("kabum-ssd", "ssd", KABUM)],
            free_shipping(KABUM),
            planned_at=datetime(2026, 12, 20, 14, 0),
        )


def test_coupon_input_is_validated_even_when_no_line_can_be_bought() -> None:
    with pytest.raises(ValueError, match="two coupons TATU10 at Kabum"):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [],
            (),
            coupons=[a_coupon("TATU10"), a_coupon("TATU10")],
            planned_at=PLANNED_AT,
        )


def test_coupons_without_a_line_to_buy_are_dropped() -> None:
    line = a_line(1, "SSD", "ssd")

    result = PlanProblem.build([line], [], (), coupons=[a_coupon("TATU10")], planned_at=PLANNED_AT)

    assert isinstance(result, Ok)
    assert result.value.unfulfillable_lines == (left_out(line, NO_OFFERS),)
    assert result.value.coupons == ()


@pytest.mark.parametrize(
    ("prices", "base", "method", "expected"),
    [
        ({CARD: "1000.00", PIX: "900.00"}, None, PIX, "900.00"),
        ({CARD: "1000.00", PIX: "900.00"}, CouponPriceBase.CARD_PRICE, PIX, "1000.00"),
        ({CARD: "1000.00", PIX: "900.00"}, CouponPriceBase.PIX_PRICE, PIX, "900.00"),
        ({PIX: "900.00"}, CouponPriceBase.CARD_PRICE, PIX, "900.00"),
        ({CARD: "1000.00", PIX: "900.00"}, None, CARD, "1000.00"),
        ({CARD: "1000.00", PIX: "900.00"}, CouponPriceBase.CARD_PRICE, CARD, "1000.00"),
    ],
)
def test_coupon_base_price_follows_the_source_setting_and_the_payment_method(
    prices: dict[PaymentMethod, str], base: CouponPriceBase | None, method: PaymentMethod, expected: str
) -> None:
    offer = a_priced_offer("kabum-ssd", KABUM, prices)
    price_bases = [] if base is None else [CouponPriceBaseRule("Kabum", base)]

    problem = built_with_coupons([offer], [], price_bases)

    assert problem.coupon_base_price_for(offer, method) == Money.of(expected)


def test_coupon_base_price_for_a_method_the_offer_does_not_accept_is_a_key_error() -> None:
    offer = a_priced_offer("kabum-ssd", KABUM, {CARD: "1000.00"})

    problem = built_with_coupons([offer], [])

    with pytest.raises(KeyError):
        problem.coupon_base_price_for(offer, PIX)


def test_the_price_base_of_another_source_does_not_apply() -> None:
    kabum_offer = a_priced_offer("kabum-ssd", KABUM, {CARD: "1000.00", PIX: "900.00"})
    pichau_offer = a_priced_offer("pichau-ssd", PICHAU, {CARD: "1000.00", PIX: "900.00"})

    problem = built_with_coupons(
        [kabum_offer, pichau_offer], [], [CouponPriceBaseRule("Pichau", CouponPriceBase.CARD_PRICE)]
    )

    assert problem.coupon_base_price_for(kabum_offer, PIX) == Money.of("900.00")
    assert problem.coupon_base_price_for(pichau_offer, PIX) == Money.of("1000.00")


def test_a_failed_coupon_is_dropped() -> None:
    failed = a_coupon("PICH5", verification=CouponVerification.FAILED)
    verified = a_coupon("TATU10", verification=CouponVerification.VERIFIED)

    problem = built_with_coupons([an_offer("kabum-ssd", "ssd", KABUM)], [failed, verified])

    assert problem.coupons == (verified,)


def test_verified_and_unverified_coupons_are_both_kept() -> None:
    unverified = a_coupon("PICH5", verification=CouponVerification.UNVERIFIED)
    verified = a_coupon("TATU10", verification=CouponVerification.VERIFIED)

    problem = built_with_coupons([an_offer("kabum-ssd", "ssd", KABUM)], [unverified, verified])

    assert problem.coupons == (unverified, verified)


def test_verified_coupons_keep_only_verified_ones_with_known_eligibility_in_order() -> None:
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("pichau-ssd", "ssd", PICHAU)]
    kabum_black = a_coupon("BLACK100", verification=CouponVerification.VERIFIED)
    kabum_category = a_coupon("CATEGORIA", verification=CouponVerification.VERIFIED, eligibility_known=False)
    kabum_tatu = a_coupon("TATU10")
    pichau_verified = a_coupon("AAA", PICHAU, verification=CouponVerification.VERIFIED)

    problem = built_with_coupons(offers, [pichau_verified, kabum_tatu, kabum_category, kabum_black])

    assert problem.coupons == (kabum_black, kabum_category, kabum_tatu, pichau_verified)
    assert problem.verified_coupons() == (kabum_black, pichau_verified)


def a_cashback_rule(
    source: str = "Kabum",
    provider: str = "Méliuz",
    kind: CashbackKind = CashbackKind.PORTAL,
    *,
    valid_until: datetime | None = None,
    provider_enabled: bool = True,
) -> CashbackRule:
    return CashbackRule(
        source, provider, kind, Decimal("3"), valid_until=valid_until, provider_enabled=provider_enabled
    )


def built_with_cashback(offers: list[Offer], cashback_rules: list[CashbackRule]) -> PlanProblem:
    groups = sorted({offer.order_group for offer in offers}, key=lambda group: group.sort_key)
    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd")],
        offers,
        free_shipping(*groups),
        cashback_rules=cashback_rules,
        planned_at=PLANNED_AT,
    )
    assert isinstance(result, Ok)
    return result.value


def test_only_usable_cashback_rules_are_kept() -> None:
    valid_until_now = a_cashback_rule(valid_until=PLANNED_AT)
    expired = a_cashback_rule("Pichau", valid_until=datetime(2026, 12, 19, 23, 59, tzinfo=BUSINESS_TIME_ZONE))
    disabled = a_cashback_rule(provider="Cuponomia", provider_enabled=False)
    unused_source = a_cashback_rule("Terabyte")
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("pichau-ssd", "ssd", PICHAU)]

    problem = built_with_cashback(offers, [valid_until_now, expired, disabled, unused_source])

    assert problem.cashback_rules == (valid_until_now,)


def test_cashback_rules_are_sorted_by_source_kind_and_provider() -> None:
    kabum_program = a_cashback_rule(provider="Kabum", kind=CashbackKind.SOURCE_PROGRAM)
    kabum_meliuz = a_cashback_rule()
    kabum_cuponomia = a_cashback_rule(provider="Cuponomia")
    pichau_meliuz = a_cashback_rule("Pichau")
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("pichau-ssd", "ssd", PICHAU)]

    problem = built_with_cashback(offers, [pichau_meliuz, kabum_program, kabum_meliuz, kabum_cuponomia])

    assert problem.cashback_rules == (kabum_cuponomia, kabum_meliuz, kabum_program, pichau_meliuz)


def test_a_source_rule_applies_to_its_marketplace_sellers() -> None:
    seller_a, seller_b = OrderGroup("Mercado Livre", "Loja A"), OrderGroup("Mercado Livre", "Loja B")
    marketplace_rule = a_cashback_rule("Mercado Livre")
    kabum_rule = a_cashback_rule()
    offers = [
        an_offer("ml-a-ssd", "ssd", seller_a),
        an_offer("ml-b-ssd", "ssd", seller_b),
        an_offer("kabum-ssd", "ssd", KABUM),
    ]

    problem = built_with_cashback(offers, [marketplace_rule, kabum_rule])

    assert problem.cashback_rules_for(seller_a) == (marketplace_rule,)
    assert problem.cashback_rules_for(seller_b) == (marketplace_rule,)
    assert problem.cashback_rules_for(KABUM) == (kabum_rule,)
    assert problem.cashback_rules_for(PICHAU) == ()


def test_without_cashback_arguments_the_problem_has_no_cashback_rules() -> None:
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], free_shipping(KABUM))

    assert problem.cashback_rules == ()


@pytest.mark.parametrize(
    ("cashback_rules", "message"),
    [
        ([a_cashback_rule(), a_cashback_rule()], "two cashback rules of Méliuz at Kabum"),
        (
            [
                a_cashback_rule(provider="Kabum", kind=CashbackKind.SOURCE_PROGRAM),
                a_cashback_rule(provider="Kabum Club", kind=CashbackKind.SOURCE_PROGRAM),
            ],
            "two own cashback programs at Kabum",
        ),
        (
            [a_cashback_rule(), a_cashback_rule("Pichau", provider_enabled=False)],
            "cashback provider Méliuz is both enabled and disabled",
        ),
    ],
)
def test_inconsistent_cashback_input_is_a_programming_error(cashback_rules: list[CashbackRule], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [an_offer("kabum-ssd", "ssd", KABUM)],
            free_shipping(KABUM),
            cashback_rules=cashback_rules,
            planned_at=PLANNED_AT,
        )


PASTA = UsefulExtra("Pasta térmica", (ProductId("pasta"),))


def built_with_extras(
    lines: list[Line],
    offers: list[Offer],
    *useful_extras: UsefulExtra,
    rules: tuple[ShippingRule, ...] = free_shipping(KABUM),
    coupons: tuple[Coupon, ...] = (),
) -> PlanProblem:
    match PlanProblem.build(lines, offers, rules, coupons=coupons, planned_at=PLANNED_AT, useful_extras=useful_extras):
        case Ok(problem):
            return problem
        case Err(rejected):
            pytest.fail(f"unexpected rejection: {rejected.message}")


def test_useful_extra_offers_join_the_problem_apart_from_the_line_candidates() -> None:
    ssd_line = a_line(1, "SSD", "ssd")
    ssd, pasta = an_offer("kabum-ssd", "ssd", KABUM), an_offer("kabum-pasta", "pasta", KABUM)

    problem = built_with_extras([ssd_line], [ssd, pasta], PASTA)

    assert problem.useful_extras == (PASTA,)
    assert problem.offers == (ssd, pasta)
    assert problem.candidate_offers_for(ssd_line) == (ssd,)
    assert problem.candidate_offers_for_extra(PASTA) == (pasta,)


def test_without_useful_extras_the_problem_has_none() -> None:
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], free_shipping(KABUM))

    assert problem.useful_extras == ()


def test_an_offer_of_a_line_product_is_never_a_useful_extra() -> None:
    fan_line = Line(1, "Fan", Quantity(1), (ProductId("fan"),), False, (), 0)
    fan_extra = UsefulExtra("Fan extra", (ProductId("fan"),))
    fan = an_offer("kabum-fan", "fan", KABUM)

    problem = built_with_extras([fan_line], [fan], fan_extra)

    assert problem.offers == (fan,)
    assert problem.candidate_offers_for_extra(fan_extra) == ()


def test_a_useful_extra_sold_only_where_no_line_is_sold_is_left_out_without_rejecting_the_plan() -> None:
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("pichau-pasta", "pasta", PICHAU)]

    problem = built_with_extras([a_line(1, "SSD", "ssd")], offers, PASTA)

    assert [offer.offer_id.value for offer in problem.offers] == ["kabum-ssd"]
    assert problem.candidate_offers_for_extra(PASTA) == ()
    assert problem.order_groups() == (KABUM,)


@pytest.mark.parametrize(
    "pasta_offers",
    [
        [],
        [an_offer("kabum-pasta", "pasta", KABUM, stock=0)],
        [an_offer("kabum-pasta", "pasta", KABUM, condition=Condition.USED)],
    ],
    ids=["no offer", "out of stock", "used"],
)
def test_a_useful_extra_that_cannot_be_bought_is_left_out(pasta_offers: list[Offer]) -> None:
    problem = built_with_extras([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM), *pasta_offers], PASTA)

    assert [offer.offer_id.value for offer in problem.offers] == ["kabum-ssd"]
    assert problem.candidate_offers_for_extra(PASTA) == ()


def test_a_useful_extra_offer_never_covers_a_line_without_offers() -> None:
    line = a_line(1, "SSD", "ssd")

    problem = built_with_extras([line], [an_offer("kabum-pasta", "pasta", KABUM)], PASTA)

    assert problem.unfulfillable_lines == (left_out(line, NO_OFFERS),)
    assert (problem.lines, problem.offers, problem.candidate_offers_for_extra(PASTA)) == ((), (), ())


def test_a_coupon_eligible_only_for_a_useful_extra_is_usable() -> None:
    pasta_coupon = a_coupon("PASTA50", eligible=("pasta",))
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("kabum-pasta", "pasta", KABUM)]

    with_extra = built_with_extras([a_line(1, "SSD", "ssd")], offers, PASTA, coupons=(pasta_coupon,))
    without_extra = built_with_extras([a_line(1, "SSD", "ssd")], offers, coupons=(pasta_coupon,))

    assert with_extra.coupons == (pasta_coupon,)
    assert without_extra.coupons == ()


STALE_SEEN_AT = PLANNED_AT - timedelta(hours=25)
RECENT_SEEN_AT = PLANNED_AT - timedelta(hours=1)
SSD_LINE = a_line(1, "SSD", "ssd")
USED_SSD_LINE = Line(1, "SSD", Quantity(1), (ProductId("ssd"),), True, ())
FRESH_KABUM_SSD = an_offer("kabum-ssd", "ssd", KABUM)
STALE_PICHAU_SSD = an_offer("pichau-ssd", "ssd", PICHAU, seen_at=STALE_SEEN_AT)
RECENT_PICHAU_SSD = an_offer("pichau-ssd", "ssd", PICHAU, seen_at=RECENT_SEEN_AT)


def built_with_staleness(
    offers: list[Offer],
    *,
    lines: tuple[Line, ...] = (SSD_LINE,),
    rules: tuple[ShippingRule, ...] = free_shipping(KABUM, PICHAU),
    failing: tuple[str, ...] = (),
    include_stale: bool = False,
    coupons: tuple[Coupon, ...] = (),
    cashback_rules: tuple[CashbackRule, ...] = (),
    useful_extras: tuple[UsefulExtra, ...] = (),
) -> PlanProblem:
    match PlanProblem.build(
        lines,
        offers,
        rules,
        planned_at=PLANNED_AT,
        coupons=coupons,
        cashback_rules=cashback_rules,
        useful_extras=useful_extras,
        failing_sources=frozenset(failing),
        include_stale=include_stale,
    ):
        case Ok(problem):
            return problem
        case Err(rejected):
            pytest.fail(f"unexpected rejection: {rejected.message}")


def test_stale_offers_are_left_out_unless_included() -> None:
    offers = [FRESH_KABUM_SSD, STALE_PICHAU_SSD]

    by_default = built_with_staleness(offers)
    on_request = built_with_staleness(offers, include_stale=True)

    assert (by_default.offers, by_default.stale_offer_ids) == ((FRESH_KABUM_SSD,), frozenset())
    assert by_default.order_groups() == (KABUM,)
    assert on_request.offers == (FRESH_KABUM_SSD, STALE_PICHAU_SSD)
    assert on_request.stale_offer_ids == {STALE_PICHAU_SSD.offer_id}


@pytest.mark.parametrize(
    ("seen_at", "is_candidate"),
    [
        (PLANNED_AT - timedelta(hours=24), True),
        (PLANNED_AT - timedelta(hours=24, seconds=1), False),
        (PLANNED_AT + timedelta(minutes=5), True),
    ],
    ids=["exactly 24 h ago", "one second older", "in the future"],
)
def test_an_offer_is_stale_only_when_strictly_older_than_24_hours(seen_at: datetime, is_candidate: bool) -> None:
    pichau_ssd = an_offer("pichau-ssd", "ssd", PICHAU, seen_at=seen_at)

    problem = built_with_staleness([FRESH_KABUM_SSD, pichau_ssd])

    assert (pichau_ssd in problem.offers) is is_candidate


def test_a_recent_offer_of_a_failing_source_is_stale() -> None:
    offers = [FRESH_KABUM_SSD, RECENT_PICHAU_SSD]

    by_default = built_with_staleness(offers, failing=("Pichau",))
    on_request = built_with_staleness(offers, failing=("Pichau",), include_stale=True)

    assert by_default.offers == (FRESH_KABUM_SSD,)
    assert on_request.offers == (FRESH_KABUM_SSD, RECENT_PICHAU_SSD)
    assert on_request.stale_offer_ids == {RECENT_PICHAU_SSD.offer_id}


def test_every_seller_of_a_failing_marketplace_is_stale() -> None:
    ml_abc = OrderGroup("Mercado Livre", "ABC")
    offers = [FRESH_KABUM_SSD, an_offer("xyz-ssd", "ssd", ML_XYZ), an_offer("abc-ssd", "ssd", ml_abc)]

    problem = built_with_staleness(offers, rules=free_shipping(KABUM, ML_XYZ, ml_abc), failing=("Mercado Livre",))

    assert problem.offers == (FRESH_KABUM_SSD,)


def test_a_failing_source_without_offers_changes_nothing() -> None:
    assert built_with_staleness([FRESH_KABUM_SSD], failing=("Terabyte",)) == built_with_staleness([FRESH_KABUM_SSD])


@pytest.mark.parametrize(
    ("pichau_ssd", "failing"),
    [(STALE_PICHAU_SSD, frozenset[str]()), (RECENT_PICHAU_SSD, frozenset({"Pichau"}))],
    ids=["too old", "failing source"],
)
def test_a_line_with_only_stale_offers_is_unfulfillable_for_that_reason(
    pichau_ssd: Offer, failing: frozenset[str]
) -> None:
    cabo, fan = a_line(2, "Cabo", "cabo"), a_line(3, "Fan", "fan")
    offers = [pichau_ssd, an_offer("kabum-fan", "fan", KABUM)]

    problem = built_with_staleness(offers, lines=(SSD_LINE, cabo, fan), failing=tuple(failing))

    assert problem.unfulfillable_lines == (left_out(SSD_LINE, ONLY_STALE), left_out(cabo, NO_OFFERS))
    assert [line.description for line in problem.unfulfillable_lines] == ["only stale offers", "no offers"]
    assert problem.lines == (fan,)


@pytest.mark.parametrize(
    "useless_offer",
    [
        *(
            an_offer("pichau-ssd", "ssd", PICHAU, seen_at=STALE_SEEN_AT, condition=condition)
            for condition in (Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN)
        ),
        an_offer("pichau-ssd", "ssd", PICHAU, seen_at=STALE_SEEN_AT, stock=0),
    ],
    ids=["used", "refurbished", "unknown", "out of stock"],
)
@pytest.mark.parametrize("include_stale", [False, True])
def test_including_stale_offers_relaxes_neither_condition_nor_stock(useless_offer: Offer, include_stale: bool) -> None:
    problem = built_with_staleness([useless_offer], include_stale=include_stale)

    assert problem.unfulfillable_lines == (left_out(SSD_LINE, NO_OFFERS),)


def test_a_stale_used_offer_is_named_when_the_line_allows_used() -> None:
    used_ssd = an_offer("pichau-ssd", "ssd", PICHAU, seen_at=STALE_SEEN_AT, condition=Condition.USED)

    problem = built_with_staleness([used_ssd], lines=(USED_SSD_LINE,))

    assert problem.unfulfillable_lines == (left_out(USED_SSD_LINE, ONLY_STALE),)


def test_a_source_with_only_stale_offers_needs_a_shipping_fee_only_when_they_are_included() -> None:
    offers = [FRESH_KABUM_SSD, STALE_PICHAU_SSD]

    assert built_with_staleness(offers, rules=free_shipping(KABUM)).offers == (FRESH_KABUM_SSD,)
    assert PlanProblem.build(
        [SSD_LINE], offers, free_shipping(KABUM), planned_at=PLANNED_AT, include_stale=True
    ) == Err(MissingShippingRules((PICHAU,)))


def test_a_stale_useful_extra_is_left_out_without_rejecting_the_plan() -> None:
    stale_pasta = an_offer("kabum-pasta", "pasta", KABUM, seen_at=STALE_SEEN_AT)
    offers = [FRESH_KABUM_SSD, stale_pasta]

    by_default = built_with_staleness(offers, useful_extras=(PASTA,))
    on_request = built_with_staleness(offers, useful_extras=(PASTA,), include_stale=True)

    assert by_default.offers == (FRESH_KABUM_SSD,)
    assert by_default.candidate_offers_for_extra(PASTA) == ()
    assert on_request.candidate_offers_for_extra(PASTA) == (stale_pasta,)
    assert on_request.stale_offer_ids == {stale_pasta.offer_id}


@pytest.mark.parametrize("condition", [Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN])
def test_including_stale_offers_keeps_useful_extras_new_only(condition: Condition) -> None:
    pasta = an_offer("kabum-pasta", "pasta", KABUM, seen_at=STALE_SEEN_AT, condition=condition)

    problem = built_with_staleness([FRESH_KABUM_SSD, pasta], useful_extras=(PASTA,), include_stale=True)

    assert problem.offers == (FRESH_KABUM_SSD,)
    assert problem.stale_offer_ids == frozenset()


def test_coupons_and_cashback_of_a_source_with_only_stale_offers_are_dropped() -> None:
    offers = [FRESH_KABUM_SSD, STALE_PICHAU_SSD]
    coupon, cashback_rule = a_coupon("PICHAU50", PICHAU), a_cashback_rule("Pichau")

    by_default = built_with_staleness(offers, coupons=(coupon,), cashback_rules=(cashback_rule,))
    on_request = built_with_staleness(offers, coupons=(coupon,), cashback_rules=(cashback_rule,), include_stale=True)

    assert (by_default.coupons, by_default.cashback_rules) == ((), ())
    assert (on_request.coupons, on_request.cashback_rules) == ((coupon,), (cashback_rule,))


def test_including_stale_offers_keeps_expired_coupons_and_cashback_out() -> None:
    a_second_ago = PLANNED_AT - timedelta(seconds=1)

    problem = built_with_staleness(
        [STALE_PICHAU_SSD],
        coupons=(a_coupon("PICHAU50", PICHAU, expires_at=a_second_ago),),
        cashback_rules=(a_cashback_rule("Pichau", valid_until=a_second_ago),),
        include_stale=True,
    )

    assert (problem.coupons, problem.cashback_rules) == ((), ())


def test_a_stale_offer_priced_by_a_pix_rule_is_still_stale() -> None:
    result = PlanProblem.build(
        [SSD_LINE],
        [STALE_PICHAU_SSD],
        free_shipping(PICHAU),
        [PixDiscountRule("Pichau", Decimal("10"))],
        planned_at=PLANNED_AT,
        include_stale=True,
    )

    assert isinstance(result, Ok)
    assert result.value.offer(STALE_PICHAU_SSD.offer_id).unit_price_for(PIX) == Money.of("90.00")
    assert result.value.stale_offer_ids == {STALE_PICHAU_SSD.offer_id}


@pytest.mark.parametrize("condition", [Condition.USED, Condition.REFURBISHED, Condition.UNKNOWN])
def test_an_offer_that_counts_as_used_is_a_candidate_only_where_used_is_allowed(condition: Condition) -> None:
    offer = an_offer("pichau-ssd", "ssd", PICHAU, condition=condition)

    assert built_with_staleness([FRESH_KABUM_SSD, offer]).offers == (FRESH_KABUM_SSD,)
    assert built_with_staleness([FRESH_KABUM_SSD, offer], lines=(USED_SSD_LINE,)).offers == (FRESH_KABUM_SSD, offer)


DEADLINE = date(2027, 1, 15)
ON_TIME_SSD = an_offer("kabum-ssd", "ssd", KABUM, expected_arrival=DEADLINE)
LATE_SSD = an_offer("pichau-ssd", "ssd", PICHAU, expected_arrival=date(2027, 1, 18))
UNDATED_SSD = an_offer("pichau-ssd", "ssd", PICHAU)


def build_for_deadline(
    offers: list[Offer],
    *,
    deadline: date | None = DEADLINE,
    lines: tuple[Line, ...] = (SSD_LINE,),
    rules: tuple[ShippingRule, ...] = free_shipping(KABUM, PICHAU),
    include_stale: bool = False,
    useful_extras: tuple[UsefulExtra, ...] = (),
) -> Result[PlanProblem, MissingShippingRules]:
    return PlanProblem.build(
        lines,
        offers,
        rules,
        planned_at=PLANNED_AT,
        useful_extras=useful_extras,
        include_stale=include_stale,
        deadline=deadline,
    )


def test_late_offers_stay_candidates_for_lines_and_the_problem_knows_their_lateness() -> None:
    result = build_for_deadline([ON_TIME_SSD, LATE_SSD])

    assert isinstance(result, Ok)
    problem = result.value
    assert problem.deadline == DEADLINE
    assert problem.candidate_offers_for(SSD_LINE) == (ON_TIME_SSD, LATE_SSD)
    assert [problem.days_late(offer) for offer in problem.offers] == [0, 3]


def test_without_a_deadline_undated_and_late_offers_are_candidates_and_nothing_is_late() -> None:
    undated = an_offer("kabum-ssd", "ssd", KABUM)

    result = build_for_deadline([undated, LATE_SSD], deadline=None)

    assert isinstance(result, Ok)
    assert result.value.offers == (undated, LATE_SSD)
    assert result.value.deadline is None
    assert [result.value.days_late(offer) for offer in result.value.offers] == [0, 0]


def test_with_a_deadline_offers_without_an_arrival_are_left_out() -> None:
    result = build_for_deadline([ON_TIME_SSD, UNDATED_SSD])

    assert isinstance(result, Ok)
    assert result.value.offers == (ON_TIME_SSD,)
    assert result.value.order_groups() == (KABUM,)


def reasons_for_deadline(
    offers: list[Offer],
    *,
    lines: tuple[Line, ...] = (SSD_LINE,),
    deadline: date | None = DEADLINE,
    include_stale: bool = False,
) -> tuple[UnfulfillableLine, ...]:
    result = build_for_deadline(offers, lines=lines, deadline=deadline, include_stale=include_stale)
    assert isinstance(result, Ok)
    return result.value.unfulfillable_lines


def test_a_line_with_only_undated_offers_is_unfulfillable_for_that_reason() -> None:
    cabo, fan_line = a_line(2, "Cabo", "cabo"), a_line(3, "Fan", "fan")
    fan = an_offer("kabum-fan", "fan", KABUM, expected_arrival=DEADLINE)

    unfulfillable = reasons_for_deadline([UNDATED_SSD, fan], lines=(SSD_LINE, cabo, fan_line))

    assert unfulfillable == (left_out(SSD_LINE, ONLY_UNDATED), left_out(cabo, NO_OFFERS))
    assert unfulfillable[0].description == "only offers without an arrival date"


def test_each_line_gets_its_own_reason() -> None:
    fan_line = a_line(2, "Fan", "fan")
    stale_ssd = an_offer("kabum-ssd", "ssd", KABUM, seen_at=STALE_SEEN_AT, expected_arrival=DEADLINE)
    undated_fan = an_offer("kabum-fan", "fan", KABUM)

    assert reasons_for_deadline([stale_ssd, undated_fan], lines=(SSD_LINE, fan_line)) == (
        left_out(SSD_LINE, ONLY_STALE),
        left_out(fan_line, ONLY_UNDATED),
    )


def test_a_line_with_a_stale_offer_and_an_undated_one_has_only_stale_offers() -> None:
    stale_ssd = an_offer("kabum-ssd", "ssd", KABUM, seen_at=STALE_SEEN_AT, expected_arrival=DEADLINE)

    assert reasons_for_deadline([UNDATED_SSD, stale_ssd]) == (left_out(SSD_LINE, ONLY_STALE),)


def test_a_line_whose_only_offer_is_stale_and_undated_is_reported_as_plainly_without_offers() -> None:
    offers = [an_offer("kabum-ssd", "ssd", KABUM, seen_at=STALE_SEEN_AT)]

    assert reasons_for_deadline(offers) == (left_out(SSD_LINE, NO_OFFERS),)
    assert reasons_for_deadline(offers, include_stale=True) == (left_out(SSD_LINE, ONLY_UNDATED),)
    assert reasons_for_deadline(offers, deadline=None) == (left_out(SSD_LINE, ONLY_STALE),)


@pytest.mark.parametrize(
    "useless_offer",
    [
        an_offer("pichau-ssd", "ssd", PICHAU, condition=Condition.USED),
        an_offer("pichau-ssd", "ssd", PICHAU, stock=0),
    ],
    ids=["used", "out of stock"],
)
def test_an_undated_offer_the_line_could_not_buy_anyway_is_not_named(useless_offer: Offer) -> None:
    assert reasons_for_deadline([useless_offer]) == (left_out(SSD_LINE, NO_OFFERS),)


def test_included_stale_offers_follow_the_deadline_rules() -> None:
    stale_late = an_offer(
        "pichau-ssd", "ssd", PICHAU, seen_at=STALE_SEEN_AT, expected_arrival=LATE_SSD.expected_arrival
    )
    stale_undated = an_offer("pichau-ssd-2", "ssd", PICHAU, seen_at=STALE_SEEN_AT)

    result = build_for_deadline([ON_TIME_SSD, stale_late, stale_undated], include_stale=True)

    assert isinstance(result, Ok)
    assert result.value.offers == (ON_TIME_SSD, stale_late)
    assert result.value.stale_offer_ids == {stale_late.offer_id}
    assert result.value.days_late(stale_late) == 3


def test_a_source_that_only_delivers_late_needs_a_shipping_fee() -> None:
    offers = [ON_TIME_SSD, LATE_SSD]

    assert build_for_deadline(offers, rules=free_shipping(KABUM)) == Err(MissingShippingRules((PICHAU,)))


def test_a_source_with_only_undated_offers_needs_no_shipping_fee() -> None:
    assert isinstance(build_for_deadline([ON_TIME_SSD, UNDATED_SSD], rules=free_shipping(KABUM)), Ok)


@pytest.mark.parametrize(
    ("deadline", "expected_arrival", "is_candidate"),
    [
        (DEADLINE, DEADLINE, True),
        (DEADLINE, date(2027, 1, 16), False),
        (DEADLINE, None, False),
        (None, date(2027, 1, 16), True),
        (None, None, True),
    ],
    ids=["on time", "late", "undated", "late without a deadline", "undated without a deadline"],
)
def test_a_useful_extra_must_arrive_on_time(
    deadline: date | None, expected_arrival: date | None, is_candidate: bool
) -> None:
    pasta = an_offer("kabum-pasta", "pasta", KABUM, expected_arrival=expected_arrival)

    result = build_for_deadline([ON_TIME_SSD, pasta], deadline=deadline, useful_extras=(PASTA,))

    assert isinstance(result, Ok)
    assert result.value.candidate_offers_for_extra(PASTA) == ((pasta,) if is_candidate else ())


def a_line_of(quantity: int, line_number: int = 1, label: str = "SSD", *, refs: tuple[str, ...] = ()) -> Line:
    return Line(line_number, label, Quantity(quantity), (ProductId(label.lower()),), False, refs)


def with_limit(offer: Offer, per_customer_limit: int) -> Offer:
    return replace(offer, per_customer_limit=per_customer_limit)


@pytest.mark.parametrize(
    ("offers", "available_units"),
    [
        ([an_offer("kabum-ssd", "ssd", KABUM, stock=2)], 2),
        ([an_offer("kabum-ssd", "ssd", KABUM, stock=1), an_offer("pichau-ssd", "ssd", PICHAU, stock=1)], 2),
        ([with_limit(an_offer("kabum-ssd", "ssd", KABUM, stock=9), 1)], 1),
        ([with_limit(an_offer("kabum-ssd", "ssd", KABUM), 2)], 2),
        (
            [
                an_offer("kabum-ssd", "ssd", KABUM, stock=1),
                an_offer("pichau-ssd", "ssd", PICHAU, seen_at=STALE_SEEN_AT),
                an_offer("used-ssd", "ssd", PICHAU, condition=Condition.USED),
                an_offer("gone-ssd", "ssd", PICHAU, stock=0),
            ],
            1,
        ),
    ],
    ids=["one offer", "two offers", "limit below stock", "limit alone", "usable offers only"],
)
def test_a_line_whose_usable_offers_have_too_few_units_has_insufficient_stock(
    offers: list[Offer], available_units: int
) -> None:
    line = a_line_of(3, refs=("TDK-000101", "TDK-000104"))

    problem = built([line], offers, free_shipping(KABUM, PICHAU))

    [unfulfillable] = problem.unfulfillable_lines
    assert unfulfillable == left_out(line, INSUFFICIENT_STOCK, available_units)
    assert unfulfillable.refs == ("TDK-000101", "TDK-000104")
    assert unfulfillable.description == f"insufficient stock ({available_units} of 3)"
    assert (problem.lines, problem.offers) == ((), ())


@pytest.mark.parametrize(
    "offers",
    [
        [an_offer("kabum-ssd", "ssd", KABUM, stock=3)],
        [an_offer("kabum-ssd", "ssd", KABUM, stock=1), an_offer("pichau-ssd", "ssd", PICHAU)],
    ],
    ids=["exactly enough", "one offer without a known limit"],
)
def test_a_line_with_enough_units_can_be_bought(offers: list[Offer]) -> None:
    line = a_line_of(3)

    problem = built([line], offers, free_shipping(KABUM, PICHAU))

    assert (problem.lines, problem.unfulfillable_lines) == ((line,), ())


def test_units_without_an_arrival_do_not_count_towards_the_stock_of_a_line_with_a_deadline() -> None:
    line = a_line_of(2)
    dated = an_offer("kabum-ssd", "ssd", KABUM, stock=1, expected_arrival=DEADLINE)

    assert reasons_for_deadline([dated, UNDATED_SSD], lines=(line,)) == (left_out(line, INSUFFICIENT_STOCK, 1),)


def test_a_source_needed_only_by_an_unfulfillable_line_influences_nothing() -> None:
    fan_line = a_line_of(1, 2, "Fan")
    pasta_at_pichau = an_offer("pichau-pasta", "pasta", PICHAU)
    offers = [an_offer("pichau-ssd", "ssd", PICHAU, stock=2), an_offer("kabum-fan", "fan", KABUM), pasta_at_pichau]

    result = PlanProblem.build(
        [a_line_of(3), fan_line],
        offers,
        free_shipping(KABUM),
        planned_at=PLANNED_AT,
        coupons=[a_coupon("PICHAU50", PICHAU)],
        cashback_rules=[a_cashback_rule("Pichau")],
        useful_extras=[PASTA],
    )

    assert isinstance(result, Ok)
    problem = result.value
    assert problem.lines == (fan_line,)
    assert [offer.offer_id.value for offer in problem.offers] == ["kabum-fan"]
    assert (problem.coupons, problem.cashback_rules, problem.order_groups()) == ((), (), (KABUM,))


def test_a_coupon_only_for_an_unfulfillable_line_is_dropped_at_a_shared_source() -> None:
    offers = [an_offer("kabum-ssd", "ssd", KABUM, stock=2), an_offer("kabum-fan", "fan", KABUM)]

    problem = built_with_staleness(
        offers, lines=(a_line_of(3), a_line_of(1, 2, "Fan")), coupons=(a_coupon("SSD50", eligible=("ssd",)),)
    )

    assert problem.coupons == ()


def test_the_product_of_an_unfulfillable_line_is_never_a_useful_extra() -> None:
    ssd_extra = UsefulExtra("SSD extra", (ProductId("ssd"),))
    offers = [an_offer("kabum-ssd", "ssd", KABUM, stock=2), an_offer("kabum-fan", "fan", KABUM)]

    problem = built_with_extras([a_line_of(3), a_line_of(1, 2, "Fan")], offers, ssd_extra)

    assert [offer.offer_id.value for offer in problem.offers] == ["kabum-fan"]
    assert problem.candidate_offers_for_extra(ssd_extra) == ()


@pytest.mark.parametrize(("reason", "available_units"), [(NO_OFFERS, 2), (INSUFFICIENT_STOCK, None)])
def test_available_units_belong_to_insufficient_stock_only(
    reason: UnfulfillableReason, available_units: int | None
) -> None:
    with pytest.raises(ValueError, match="available units"):
        left_out(SSD_LINE, reason, available_units)


def test_the_reasons_have_stable_codes() -> None:
    # Saved in the database and shown to other contexts (D5).
    assert [reason.value for reason in UnfulfillableReason] == [
        "identifier_conflict",
        "no_usable_identifier",
        "ambiguous_model",
        "only_stale_offers",
        "only_undated_offers",
        "no_offers",
        "insufficient_stock",
        "no_valid_combination",
    ]
    no_combination = left_out(SSD_LINE, UnfulfillableReason.NO_VALID_COMBINATION)
    assert no_combination.description == "no valid combination of offers"


def test_a_problem_without_some_lines_drops_what_only_they_could_use() -> None:
    fan_line = a_line_of(1, 2, "Fan")
    ssd_coupon, fan_coupon = a_coupon("SSD50", eligible=("ssd",)), a_coupon("FAN5", eligible=("fan",))
    offers = [
        an_offer("kabum-ssd", "ssd", KABUM),
        an_offer("pichau-ssd", "ssd", PICHAU),
        an_offer("kabum-fan", "fan", KABUM),
        an_offer("kabum-pasta", "pasta", KABUM),
        an_offer("pichau-pasta", "pasta", PICHAU),
    ]
    problem = built_with_staleness(
        offers, lines=(SSD_LINE, fan_line), coupons=(ssd_coupon, fan_coupon), useful_extras=(PASTA,)
    )

    without_ssd = problem.without_lines({1})

    assert len(problem.offers) == 5
    assert without_ssd.lines == (fan_line,)
    assert [offer.offer_id.value for offer in without_ssd.offers] == ["kabum-fan", "kabum-pasta"]
    assert without_ssd.coupons == (fan_coupon,)
    assert without_ssd.requested_products == problem.requested_products


def a_rejected_line(line_number: int, rejection: LineRejection, *refs: str) -> Line:
    return Line(line_number, "Rejected", Quantity(2), (), False, refs, rejection=rejection)


@pytest.mark.parametrize(
    ("rejection", "reason", "description"),
    [
        (LineRejection.IDENTIFIER_CONFLICT, UnfulfillableReason.IDENTIFIER_CONFLICT, "identifier conflict"),
        (LineRejection.NO_USABLE_IDENTIFIER, UnfulfillableReason.NO_USABLE_IDENTIFIER, "no usable identifier"),
        (LineRejection.AMBIGUOUS_MODEL, UnfulfillableReason.AMBIGUOUS_MODEL, "ambiguous brand and model"),
    ],
)
def test_a_rejected_line_is_set_apart_with_its_reason_and_refs_and_the_others_stay(
    rejection: LineRejection, reason: UnfulfillableReason, description: str
) -> None:
    rejected, ssd = a_rejected_line(1, rejection, "pc-1", "pc-2"), a_line(2, "SSD", "ssd")

    problem = built([rejected, ssd], [an_offer("kabum-ssd", "ssd", KABUM)], free_shipping(KABUM))

    assert problem.lines == (ssd,)
    assert problem.unfulfillable_lines == (left_out(rejected, reason),)
    assert problem.unfulfillable_lines[0].refs == ("pc-1", "pc-2")
    assert problem.unfulfillable_lines[0].description == description


def test_rejected_lines_and_lines_without_offers_are_listed_in_line_order() -> None:
    lines = [
        a_line(1, "Cabo", "cabo"),
        a_rejected_line(2, LineRejection.AMBIGUOUS_MODEL),
        a_line(3, "Fan", "fan"),
        a_rejected_line(4, LineRejection.IDENTIFIER_CONFLICT),
    ]

    problem = built(lines, [], ())

    assert [line.line_number for line in problem.unfulfillable_lines] == [1, 2, 3, 4]
    assert (problem.lines, problem.offers) == ((), ())


def test_a_rejected_line_keeps_no_product_out_of_the_useful_extras() -> None:
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("kabum-fan", "fan", KABUM)]
    extra = UsefulExtra("Fan", (ProductId("fan"),))

    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd"), a_rejected_line(2, LineRejection.IDENTIFIER_CONFLICT)],
        offers,
        free_shipping(KABUM),
        planned_at=PLANNED_AT,
        useful_extras=[extra],
    )

    assert isinstance(result, Ok)
    assert [offer.offer_id.value for offer in result.value.candidate_offers_for_extra(extra)] == ["kabum-fan"]
