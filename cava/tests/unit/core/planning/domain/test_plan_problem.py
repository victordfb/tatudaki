from datetime import datetime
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
from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.plan_problem import LinesWithoutOffers, MissingShippingRules, PlanProblem
from cava.core.planning.domain.shopping_list import Line, UsefulExtra
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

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
) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=condition,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of("100.00")}),
        stock=stock,
        per_customer_limit=None,
        seen_at=datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE),
        expected_arrival=None,
    )


def free_shipping(*groups: OrderGroup) -> tuple[ShippingRule, ...]:
    return tuple(ShippingRule(group, Money.zero()) for group in groups)


def built(lines: list[Line], offers: list[Offer], rules: tuple[ShippingRule, ...]) -> PlanProblem:
    match PlanProblem.build(lines, offers, rules):
        case Ok(problem):
            return problem
        case Err(rejected):
            pytest.fail(f"unexpected rejection: {rejected.message}")


def test_lines_without_any_candidate_offer_are_rejected_in_line_order() -> None:
    lines = [a_line(1, "Ryzen", "ryzen"), a_line(2, "SSD", "ssd"), a_line(3, "Cabo", "cabo")]
    offers = [an_offer("kabum-ssd", "ssd", KABUM)]

    assert PlanProblem.build(lines, offers, free_shipping(KABUM)) == Err(LinesWithoutOffers(("Ryzen", "Cabo")))


def test_a_line_whose_only_offer_has_zero_stock_has_no_offers() -> None:
    result = PlanProblem.build([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM, stock=0)], ())

    assert result == Err(LinesWithoutOffers(("SSD",)))


def test_a_used_offer_is_not_a_candidate_for_a_new_only_line() -> None:
    offers = [an_offer("kabum-ssd", "ssd", KABUM, condition=Condition.USED)]

    assert PlanProblem.build([a_line(1, "SSD", "ssd")], offers, free_shipping(KABUM)) == Err(
        LinesWithoutOffers(("SSD",))
    )


def test_lines_without_offers_are_reported_before_missing_shipping_rules() -> None:
    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd"), a_line(2, "Cabo", "cabo")], [an_offer("kabum-ssd", "ssd", KABUM)], ()
    )

    assert result == Err(LinesWithoutOffers(("Cabo",)))


def test_missing_shipping_rules_are_reported_only_for_groups_of_candidate_offers_sorted() -> None:
    offers = [
        an_offer("pichau-ssd", "ssd", PICHAU),
        an_offer("xyz-ssd", "ssd", ML_XYZ),
        an_offer("kabum-ssd", "ssd", KABUM),
        an_offer("other-cabo", "cabo", OrderGroup("Terabyte")),
    ]

    result = PlanProblem.build([a_line(1, "SSD", "ssd")], offers, free_shipping(KABUM))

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


def test_shipping_fee_lookup() -> None:
    rules = (ShippingRule(KABUM, Money.of("25.00")), ShippingRule(PICHAU, Money.zero()))
    problem = built([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], rules)

    assert problem.shipping_fee_for(KABUM) == Money.of("25.00")
    with pytest.raises(KeyError):
        problem.shipping_fee_for(ML_XYZ)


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

    assert problem.shipping_for(KABUM, Money.of(items_subtotal)) == Money.of(expected_shipping)


def test_pix_rules_price_only_the_offers_of_their_source() -> None:
    terabyte = OrderGroup("Terabyte")
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("terabyte-ssd", "ssd", terabyte)]

    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd")], offers, free_shipping(KABUM, terabyte), [PixDiscountRule("Kabum", Decimal("10"))]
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
    )

    assert isinstance(result, Ok)
    assert result.value.offer(OfferId("xyz-ssd")).unit_price_for(PaymentMethod.PIX) == Money.of("95.00")


def test_two_pix_rules_for_one_source_are_a_programming_error() -> None:
    rules = [PixDiscountRule("Kabum", Decimal("10")), PixDiscountRule("Kabum", Decimal("5"))]

    with pytest.raises(ValueError, match="two PIX rules for Kabum"):
        PlanProblem.build([a_line(1, "SSD", "ssd")], [an_offer("kabum-ssd", "ssd", KABUM)], free_shipping(KABUM), rules)


def test_without_pix_rules_offers_keep_their_listed_prices() -> None:
    offer = an_offer("kabum-ssd", "ssd", KABUM)

    problem = built([a_line(1, "SSD", "ssd")], [offer], free_shipping(KABUM))

    assert problem.offers == (offer,)


PLANNED_AT = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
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


def test_coupons_need_the_planning_instant() -> None:
    with pytest.raises(ValueError, match="planning with coupons needs the planning instant"):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [an_offer("kabum-ssd", "ssd", KABUM)],
            free_shipping(KABUM),
            coupons=[a_coupon("TATU10")],
        )


def test_the_planning_instant_cannot_be_naive() -> None:
    with pytest.raises(ValueError, match="naive"):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [an_offer("kabum-ssd", "ssd", KABUM)],
            free_shipping(KABUM),
            planned_at=datetime(2026, 12, 20, 14, 0),
        )


def test_coupon_input_is_validated_even_when_the_problem_is_rejected() -> None:
    with pytest.raises(ValueError, match="two coupons TATU10 at Kabum"):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [],
            (),
            coupons=[a_coupon("TATU10"), a_coupon("TATU10")],
            planned_at=PLANNED_AT,
        )


def test_valid_coupons_do_not_change_a_rejection() -> None:
    result = PlanProblem.build([a_line(1, "SSD", "ssd")], [], (), coupons=[a_coupon("TATU10")], planned_at=PLANNED_AT)

    assert result == Err(LinesWithoutOffers(("SSD",)))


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


def test_cashback_rules_need_the_planning_instant() -> None:
    with pytest.raises(ValueError, match="planning with cashback rules needs the planning instant"):
        PlanProblem.build(
            [a_line(1, "SSD", "ssd")],
            [an_offer("kabum-ssd", "ssd", KABUM)],
            free_shipping(KABUM),
            cashback_rules=[a_cashback_rule()],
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
    result = PlanProblem.build(
        [a_line(1, "SSD", "ssd")],
        [an_offer("kabum-pasta", "pasta", KABUM)],
        free_shipping(KABUM),
        useful_extras=(PASTA,),
    )

    assert result == Err(LinesWithoutOffers(("SSD",)))


def test_a_coupon_eligible_only_for_a_useful_extra_is_usable() -> None:
    pasta_coupon = a_coupon("PASTA50", eligible=("pasta",))
    offers = [an_offer("kabum-ssd", "ssd", KABUM), an_offer("kabum-pasta", "pasta", KABUM)]

    with_extra = built_with_extras([a_line(1, "SSD", "ssd")], offers, PASTA, coupons=(pasta_coupon,))
    without_extra = built_with_extras([a_line(1, "SSD", "ssd")], offers, coupons=(pasta_coupon,))

    assert with_extra.coupons == (pasta_coupon,)
    assert without_extra.coupons == ()
