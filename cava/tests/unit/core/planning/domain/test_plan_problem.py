from datetime import datetime
from decimal import Decimal

import pytest

from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.plan_problem import LinesWithoutOffers, MissingShippingRules, PlanProblem
from cava.core.planning.domain.shopping_list import Line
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
