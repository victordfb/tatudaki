from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

import pytest

from cava.core.planning.application.commands.create_buy_plan import (
    SOLVER_TIME_LIMIT,
    BuyPlanCreated,
    CreateBuyPlan,
    CreateBuyPlanError,
    InvalidShoppingList,
    ItemIdentifiers,
    LineResolution,
    MissingShippingFees,
    PlanningFailed,
    ShoppingListLine,
    UsefulExtraItem,
)
from cava.core.planning.application.handlers.create_buy_plan_handler import CreateBuyPlanHandler
from cava.core.planning.application.ports.plan_solver import SolverGaveUp
from cava.core.planning.application.ports.product_resolver import LineProducts
from cava.core.planning.domain.buy_plan import AppliedCoupon, BuyPlan, BuyPlanId, ExtraItem
from cava.core.planning.domain.cashback import CashbackKind, CashbackRule, EarnedCashback
from cava.core.planning.domain.coupon import (
    AmountOff,
    Coupon,
    CouponCode,
    CouponPriceBase,
    CouponPriceBaseRule,
    CouponVerification,
)
from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.plan_problem import (
    Allocation,
    CouponUse,
    PlanProblem,
    PlanSolution,
    SingleStoreSolution,
    UnfulfillableReason,
)
from cava.core.planning.domain.shopping_list import (
    DEFAULT_EXTRA_UNITS_CAP,
    LineRejection,
    ShoppingList,
    ShoppingListId,
    UsefulExtra,
)
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.in_memory import (
    InMemoryBuyPlanRepository,
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
    InMemoryShoppingListRepository,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
PICHAU = OrderGroup("Pichau")
MERCADO_LIVRE_XYZ = OrderGroup("Mercado Livre", "XYZ")
RYZEN_LINE = ShoppingListLine("Ryzen 5 7600", 3, ("ryzen-5-7600",), refs=("ref-a",))


def an_offer(offer_id: str, product: str, group: OrderGroup, card_price: str, **limits: int | None) -> Offer:
    return Offer(
        offer_id=OfferId(offer_id),
        product_id=ProductId(product),
        order_group=group,
        condition=Condition.NEW,
        unit_prices=frozendict({PaymentMethod.CARD: Money.of(card_price)}),
        stock=limits.get("stock"),
        per_customer_limit=limits.get("per_customer_limit"),
        seen_at=NOW,
        expected_arrival=None,
    )


RYZEN_OFFERS = (
    an_offer("kabum-ryzen-5-7600", "ryzen-5-7600", KABUM, "1049.00", per_customer_limit=2),
    an_offer("pichau-ryzen-5-7600", "ryzen-5-7600", PICHAU, "1079.00", stock=10),
)
FREE_SHIPPING = (ShippingRule(KABUM, Money.zero()), ShippingRule(PICHAU, Money.zero()))


class StubPlanSolver:
    def __init__(self, outcome: Result[PlanSolution, SolverGaveUp]) -> None:
        self._outcome = outcome
        self.received: list[tuple[PlanProblem, timedelta]] = []

    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]:
        self.received.append((problem, time_limit))
        return self._outcome


RYZEN_SPLIT = PlanSolution(
    (
        Allocation(1, OfferId("kabum-ryzen-5-7600"), PaymentMethod.CARD, Quantity(2)),
        Allocation(1, OfferId("pichau-ryzen-5-7600"), PaymentMethod.CARD, Quantity(1)),
    ),
    proven_optimal=True,
)
RYZEN_SPLIT_SOLVED: Result[PlanSolution, SolverGaveUp] = Ok(RYZEN_SPLIT)


class RecordingShoppingListRepository(InMemoryShoppingListRepository):
    def __init__(self) -> None:
        super().__init__()
        self.added: list[ShoppingList] = []

    def add(self, shopping_list: ShoppingList) -> None:
        super().add(shopping_list)
        self.added.append(shopping_list)


class StubProductResolver:
    def __init__(self, answers: tuple[LineProducts, ...]) -> None:
        self._answers = answers
        self.received: list[tuple[tuple[ItemIdentifiers, ...], ...]] = []

    def resolve(self, lines: tuple[tuple[ItemIdentifiers, ...], ...]) -> tuple[LineProducts, ...]:
        self.received.append(lines)
        return self._answers


class HandlerFixture:
    def __init__(
        self,
        solver_outcome: Result[PlanSolution, SolverGaveUp] = RYZEN_SPLIT_SOLVED,
        offers: tuple[Offer, ...] = RYZEN_OFFERS,
        shipping_rules: tuple[ShippingRule, ...] = FREE_SHIPPING,
        pix_rules: tuple[PixDiscountRule, ...] = (),
        coupons: tuple[Coupon, ...] = (),
        coupon_price_bases: tuple[CouponPriceBaseRule, ...] = (),
        cashback_rules: tuple[CashbackRule, ...] = (),
        failing_sources: tuple[str, ...] = (),
        offer_catalog: InMemoryOfferCatalog | None = None,
        resolved_lines: tuple[LineProducts, ...] = (),
    ) -> None:
        self.resolver = StubProductResolver(resolved_lines)
        self.shopping_lists = RecordingShoppingListRepository()
        self.buy_plans = InMemoryBuyPlanRepository()
        self.solver = StubPlanSolver(solver_outcome)
        self.handler = CreateBuyPlanHandler(
            self.shopping_lists,
            self.buy_plans,
            offer_catalog or InMemoryOfferCatalog(offers, shipping_rules, pix_rules, failing_sources),
            InMemoryCouponCatalog(coupons, coupon_price_bases),
            InMemoryCashbackCatalog(cashback_rules),
            self.solver,
            self.resolver,
            FakeClock(NOW),
        )

    def saved_plan(self, result: Result[BuyPlanCreated, CreateBuyPlanError]) -> BuyPlan:
        """The plan of a successful request, after checking that its list was saved too."""
        assert isinstance(result, Ok)
        buy_plan = self.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
        assert buy_plan is not None
        assert [each.shopping_list_id for each in self.shopping_lists.added] == [buy_plan.shopping_list_id]
        return buy_plan

    def nothing_persisted(self) -> bool:
        return self.shopping_lists.added == [] and self.buy_plans.list_all() == ()


def test_creates_and_saves_the_list_and_the_plan() -> None:
    fixture = HandlerFixture()

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), mode="quote"))

    assert isinstance(result, Ok)
    created: BuyPlanCreated = result.value
    assert created.pay_now == Money.of("3177.00")
    shopping_list = fixture.shopping_lists.get(ShoppingListId(created.shopping_list_id))
    assert shopping_list is not None
    assert shopping_list.name == "Ryzen split"
    assert shopping_list.mode is PlanningMode.QUOTE
    assert shopping_list.created_at == NOW
    assert shopping_list.lines[0].refs == ("ref-a",)
    buy_plan = fixture.buy_plans.get(BuyPlanId(created.buy_plan_id))
    assert buy_plan is not None
    assert buy_plan.created_at == NOW
    assert buy_plan.shopping_list_id == shopping_list.shopping_list_id
    assert [order.order_group for order in buy_plan.source_orders] == [KABUM, PICHAU]


def test_solves_with_the_shared_time_limit_and_only_candidate_offers() -> None:
    fixture = HandlerFixture()

    fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    [(problem, time_limit)] = fixture.solver.received
    assert time_limit == SOLVER_TIME_LIMIT
    assert {offer.offer_id.value for offer in problem.offers} == {"kabum-ryzen-5-7600", "pichau-ryzen-5-7600"}


def test_an_invalid_list_is_rejected_with_every_problem() -> None:
    fixture = HandlerFixture()

    result = fixture.handler.handle(CreateBuyPlan(" ", (ShoppingListLine("Ryzen", 0, ("ryzen-5-7600",)),)))

    assert result == Err(
        InvalidShoppingList(("the shopping list name is blank", "line 1: quantity must be at least 1, got 0"))
    )
    assert fixture.nothing_persisted()
    assert fixture.solver.received == []


B650_LINE = ShoppingListLine("Placa-mãe B650", 1, ("b650",), refs=("ref-b",))


def reasons_of(plan: BuyPlan) -> list[tuple[int, UnfulfillableReason, int | None]]:
    return [(line.line_number, line.reason, line.available_units) for line in plan.unfulfillable_lines]


def test_a_line_without_offers_makes_the_plan_incomplete_and_the_rest_is_bought() -> None:
    fixture = HandlerFixture()

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE, B650_LINE)))

    plan = fixture.saved_plan(result)
    assert isinstance(result, Ok)
    assert result.value.is_complete is plan.is_complete is False
    assert reasons_of(plan) == [(2, UnfulfillableReason.NO_OFFERS, None)]
    assert plan.unfulfillable_lines[0].refs == ("ref-b",)
    assert result.value.real_total == Money.of("3177.00")
    [(problem, _)] = fixture.solver.received
    assert [line.line_number for line in problem.lines] == [1]


def assert_an_empty_plan_is_saved_without_solving(
    fixture: HandlerFixture, result: Result[BuyPlanCreated, CreateBuyPlanError]
) -> BuyPlan:
    plan = fixture.saved_plan(result)
    assert isinstance(result, Ok)
    created = result.value
    assert (plan.source_orders, plan.data_as_of, plan.single_store) == ((), None, None)
    assert created.pay_now == created.cashback == created.real_total == Money.zero()
    assert (created.is_complete, created.proven_optimal, created.deadline_met) == (False, True, None)
    assert fixture.solver.received == []
    return plan


def test_a_complete_plan_says_so() -> None:
    fixture = HandlerFixture()

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    plan = fixture.saved_plan(result)
    assert isinstance(result, Ok)
    assert result.value.is_complete is plan.is_complete is True
    assert plan.unfulfillable_lines == ()


@pytest.mark.parametrize("proven_optimal", [True, False])
def test_the_plan_says_whether_the_solver_proved_it(proven_optimal: bool) -> None:
    fixture = HandlerFixture(solver_outcome=Ok(replace(RYZEN_SPLIT, proven_optimal=proven_optimal)))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    plan = fixture.saved_plan(result)
    assert isinstance(result, Ok)
    assert result.value.proven_optimal is plan.proven_optimal is proven_optimal


def test_the_lines_the_solver_leaves_out_have_no_valid_combination() -> None:
    solution = replace(RYZEN_SPLIT, uncovered_lines=frozenset({2}))
    fixture = HandlerFixture(
        solver_outcome=Ok(solution), offers=(*RYZEN_OFFERS, an_offer("kabum-b650", "b650", KABUM, "900.00"))
    )

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE, B650_LINE)))

    assert reasons_of(fixture.saved_plan(result)) == [(2, UnfulfillableReason.NO_VALID_COMBINATION, None)]


def test_the_saved_plan_has_both_baselines() -> None:
    pichau_only = (Allocation(1, OfferId("pichau-ryzen-5-7600"), PaymentMethod.CARD, Quantity(3)),)
    solution = replace(RYZEN_SPLIT, single_store=SingleStoreSolution(pichau_only))
    fixture = HandlerFixture(solver_outcome=Ok(solution))

    plan = fixture.saved_plan(fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,))))

    assert plan.single_store is not None
    assert (plan.single_store.order_group, plan.single_store.total) == (PICHAU, Money.of("3237.00"))
    assert plan.cheapest_per_item_total == Money.of("3177.00")


def test_groups_without_a_shipping_fee_are_named_by_display_name() -> None:
    offers = (*RYZEN_OFFERS, an_offer("ml-xyz-ryzen-5-7600", "ryzen-5-7600", MERCADO_LIVRE_XYZ, "999.00"))
    fixture = HandlerFixture(offers=offers, shipping_rules=(ShippingRule(KABUM, Money.zero()),))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    assert result == Err(MissingShippingFees(("Mercado Livre \u00b7 XYZ", "Pichau")))
    assert fixture.nothing_persisted()


def test_a_solver_without_a_plan_fails_the_planning_and_nothing_is_saved() -> None:
    fixture = HandlerFixture(solver_outcome=Err(SolverGaveUp("Time limit reached")))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    assert result == Err(PlanningFailed("Time limit reached"))
    assert fixture.nothing_persisted()


def test_source_pix_rules_from_the_catalog_price_the_plan() -> None:
    b650_offer = an_offer("kabum-b650", "b650", KABUM, "1099.90")
    solution = PlanSolution((Allocation(1, OfferId("kabum-b650"), PaymentMethod.PIX, Quantity(1)),), True)
    fixture = HandlerFixture(
        solver_outcome=Ok(solution),
        offers=(b650_offer,),
        shipping_rules=(ShippingRule(KABUM, Money.zero()),),
        pix_rules=(PixDiscountRule("Kabum", Decimal("10")), PixDiscountRule("Pichau", Decimal("15"))),
    )

    result = fixture.handler.handle(CreateBuyPlan("B650", (ShoppingListLine("Placa-mãe B650", 1, ("b650",)),)))

    assert isinstance(result, Ok)
    [(problem, _)] = fixture.solver.received
    assert problem.offer(OfferId("kabum-b650")).unit_price_for(PaymentMethod.PIX) == Money.of("989.91")
    buy_plan = fixture.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert buy_plan is not None
    [order] = buy_plan.source_orders
    assert order.payment_method is PaymentMethod.PIX
    assert order.items[0].unit_price == Money.of("989.91")
    assert result.value.pay_now == Money.of("989.91")


def a_fixed_coupon(code: str, group: OrderGroup, amount: str, expires_at: datetime | None = None) -> Coupon:
    return Coupon(
        CouponCode(code),
        group,
        AmountOff(Money.of(amount)),
        expires_at=expires_at,
        verification=CouponVerification.VERIFIED,
    )


def test_coupons_and_price_bases_of_the_candidate_groups_reach_the_problem() -> None:
    kabum_coupon = a_fixed_coupon("TATU100", KABUM, "100.00")
    pichau_coupon = a_fixed_coupon("PICHAU50", PICHAU, "50.00")
    kabum_base = CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE)
    fixture = HandlerFixture(
        coupons=(kabum_coupon, a_fixed_coupon("ML30", MERCADO_LIVRE_XYZ, "30.00"), pichau_coupon),
        coupon_price_bases=(CouponPriceBaseRule("Terabyte", CouponPriceBase.CARD_PRICE), kabum_base),
    )

    fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    [(problem, _)] = fixture.solver.received
    assert problem.coupons == (kabum_coupon, pichau_coupon)
    assert problem.coupon_price_bases == (kabum_base,)


def test_coupons_are_checked_for_expiry_at_the_clock_instant() -> None:
    expiring_now = a_fixed_coupon("NATAL50", KABUM, "50.00", expires_at=NOW)
    expired_a_second_ago = a_fixed_coupon("BLACK50", PICHAU, "50.00", expires_at=NOW - timedelta(seconds=1))
    fixture = HandlerFixture(coupons=(expiring_now, expired_a_second_ago))

    fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    [(problem, _)] = fixture.solver.received
    assert problem.coupons == (expiring_now,)


def test_a_used_coupon_discounts_the_plan() -> None:
    solution = PlanSolution(
        RYZEN_SPLIT.allocations, proven_optimal=True, coupon_uses=(CouponUse(KABUM, CouponCode("TATU100")),)
    )
    fixture = HandlerFixture(solver_outcome=Ok(solution), coupons=(a_fixed_coupon("TATU100", KABUM, "100.00"),))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    assert isinstance(result, Ok)
    assert result.value.pay_now == Money.of("3077.00")
    buy_plan = fixture.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert buy_plan is not None
    kabum_order, pichau_order = buy_plan.source_orders
    assert kabum_order.coupons == (AppliedCoupon(CouponCode("TATU100"), Money.of("100.00")),)
    assert kabum_order.total == Money.of("1998.00")
    assert pichau_order.coupons == ()


def a_portal_rule(source: str, percent: str, valid_until: datetime | None = None) -> CashbackRule:
    return CashbackRule(source, "Méliuz", CashbackKind.PORTAL, Decimal(percent), valid_until=valid_until)


def test_cashback_rules_of_the_candidate_sources_reach_the_problem() -> None:
    kabum_rule = a_portal_rule("Kabum", "3")
    pichau_rule = a_portal_rule("Pichau", "2")
    fixture = HandlerFixture(cashback_rules=(a_portal_rule("Terabyte", "5"), pichau_rule, kabum_rule))

    fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    [(problem, _)] = fixture.solver.received
    assert problem.cashback_rules == (kabum_rule, pichau_rule)


def test_cashback_rules_are_checked_for_expiry_at_the_clock_instant() -> None:
    valid_until_now = a_portal_rule("Kabum", "3", valid_until=NOW)
    expired_a_second_ago = a_portal_rule("Pichau", "2", valid_until=NOW - timedelta(seconds=1))
    fixture = HandlerFixture(cashback_rules=(valid_until_now, expired_a_second_ago))

    fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    [(problem, _)] = fixture.solver.received
    assert problem.cashback_rules == (valid_until_now,)


def test_the_created_plan_carries_its_cashback_and_real_total() -> None:
    fixture = HandlerFixture(cashback_rules=(a_portal_rule("Kabum", "3"),))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    assert isinstance(result, Ok)
    assert result.value.pay_now == Money.of("3177.00")
    assert result.value.cashback == Money.of("62.94")
    assert result.value.real_total == Money.of("3114.06")
    buy_plan = fixture.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert buy_plan is not None
    kabum_order, pichau_order = buy_plan.source_orders
    assert kabum_order.earned_cashback == (EarnedCashback("Méliuz", CashbackKind.PORTAL, Money.of("62.94")),)
    assert pichau_order.earned_cashback == ()


PASTA_ITEM = UsefulExtraItem("Pasta térmica", ("pasta",))
PASTA_OFFER = an_offer("kabum-pasta", "pasta", KABUM, "25.00")


def test_the_command_defaults_match_the_domain() -> None:
    assert RYZEN_LINE.extra_units_cap == DEFAULT_EXTRA_UNITS_CAP == 1
    assert CreateBuyPlan("Ryzen split", (RYZEN_LINE,)).useful_extras == ()


def test_caps_and_useful_extras_reach_the_saved_list_and_the_solver() -> None:
    fixture = HandlerFixture(offers=(*RYZEN_OFFERS, PASTA_OFFER))
    line = ShoppingListLine("Ryzen 5 7600", 3, ("ryzen-5-7600",), extra_units_cap=0)

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (line,), useful_extras=(PASTA_ITEM,)))

    assert isinstance(result, Ok)
    pasta = UsefulExtra("Pasta térmica", (ProductId("pasta"),))
    [shopping_list] = fixture.shopping_lists.added
    assert shopping_list.lines[0].extra_units_cap == 0
    assert shopping_list.useful_extras == (pasta,)
    [(problem, _)] = fixture.solver.received
    assert problem.lines[0].extra_units_cap == 0
    assert problem.candidate_offers_for_extra(pasta) == (PASTA_OFFER,)


@pytest.mark.parametrize("mode", ["purchase", "quote"])
def test_the_created_totals_include_the_extras_in_both_modes(mode: Literal["purchase", "quote"]) -> None:
    extra_allocation = Allocation(None, OfferId("kabum-pasta"), PaymentMethod.CARD, Quantity(1))
    solution = PlanSolution((*RYZEN_SPLIT.allocations, extra_allocation), proven_optimal=True)
    fixture = HandlerFixture(solver_outcome=Ok(solution), offers=(*RYZEN_OFFERS, PASTA_OFFER))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), mode, (PASTA_ITEM,)))

    assert isinstance(result, Ok)
    assert result.value.pay_now == result.value.real_total == Money.of("3202.00")
    buy_plan = fixture.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert buy_plan is not None
    assert buy_plan.source_orders[0].extras == (
        ExtraItem(
            None,
            "Pasta térmica",
            ProductId("pasta"),
            OfferId("kabum-pasta"),
            PaymentMethod.CARD,
            Quantity(1),
            Money.of("25.00"),
        ),
    )


def test_invalid_caps_and_useful_extras_are_reported_with_every_other_problem() -> None:
    fixture = HandlerFixture()
    lines = (ShoppingListLine("Ryzen", 0, ("ryzen-5-7600",), extra_units_cap=-1),)

    result = fixture.handler.handle(CreateBuyPlan(" ", lines, useful_extras=(UsefulExtraItem("", ()),)))

    assert result == Err(
        InvalidShoppingList(
            (
                "the shopping list name is blank",
                "line 1: quantity must be at least 1, got 0",
                "line 1: the extra units cap must be at least 0, got -1",
                "useful extra 1: the label is blank",
                "useful extra 1: no accepted products",
            )
        )
    )
    assert fixture.nothing_persisted()


STALE_SEEN_AT = NOW - timedelta(hours=24, seconds=1)
STALE_RYZEN_OFFERS = tuple(replace(offer, seen_at=STALE_SEEN_AT) for offer in RYZEN_OFFERS)


def test_stale_offers_are_excluded_by_default() -> None:
    assert CreateBuyPlan("Ryzen split", (RYZEN_LINE,)).include_stale is False


def test_only_stale_offers_give_an_empty_plan_that_says_so() -> None:
    fixture = HandlerFixture(offers=STALE_RYZEN_OFFERS)

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE, B650_LINE)))

    plan = assert_an_empty_plan_is_saved_without_solving(fixture, result)
    assert reasons_of(plan) == [
        (1, UnfulfillableReason.ONLY_STALE_OFFERS, None),
        (2, UnfulfillableReason.NO_OFFERS, None),
    ]


def test_the_failing_sources_of_the_catalog_make_their_offers_stale() -> None:
    fixture = HandlerFixture(solver_outcome=Err(SolverGaveUp("stub")), failing_sources=("Pichau", "Terabyte"))

    fixture.handler.handle(CreateBuyPlan("Ryzen split", (replace(RYZEN_LINE, quantity=2),)))

    [(problem, _)] = fixture.solver.received
    assert [offer.offer_id.value for offer in problem.offers] == ["kabum-ryzen-5-7600"]


@pytest.mark.parametrize(
    ("offers", "failing_sources", "expected_as_of"),
    [(STALE_RYZEN_OFFERS, (), STALE_SEEN_AT), (RYZEN_OFFERS, ("Pichau",), NOW)],
    ids=["too old", "failing source"],
)
def test_include_stale_reaches_the_problem_and_the_saved_plan_is_flagged(
    offers: tuple[Offer, ...], failing_sources: tuple[str, ...], expected_as_of: datetime
) -> None:
    fixture = HandlerFixture(offers=offers, failing_sources=failing_sources)

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), include_stale=True))

    assert isinstance(result, Ok)
    buy_plan = fixture.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert buy_plan is not None
    assert (buy_plan.data_as_of, buy_plan.uses_stale_data) == (expected_as_of, True)


def test_a_plan_of_fresh_offers_has_an_as_of_and_no_flag() -> None:
    fixture = HandlerFixture()

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), include_stale=True))

    assert isinstance(result, Ok)
    buy_plan = fixture.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert buy_plan is not None
    assert (buy_plan.data_as_of, buy_plan.uses_stale_data) == (NOW, False)


def test_stale_stock_does_not_count_towards_the_available_units() -> None:
    kabum, pichau = RYZEN_OFFERS
    fixture = HandlerFixture(offers=(kabum, replace(pichau, seen_at=STALE_SEEN_AT)))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    plan = assert_an_empty_plan_is_saved_without_solving(fixture, result)
    assert reasons_of(plan) == [(1, UnfulfillableReason.INSUFFICIENT_STOCK, 2)]


class ReviewCountCatalog(InMemoryOfferCatalog):
    """Records the products whose review count was asked for."""

    def __init__(self, offers: tuple[Offer, ...], count: int) -> None:
        super().__init__(offers, FREE_SHIPPING, listings_awaiting_review=count)
        self.asked_for: list[frozenset[ProductId]] = []

    def listings_awaiting_review_for(self, product_ids: frozenset[ProductId]) -> int:
        self.asked_for.append(product_ids)
        return super().listings_awaiting_review_for(product_ids)


def test_the_review_count_covers_lines_and_useful_extras_and_is_saved_with_the_plan() -> None:
    catalog = ReviewCountCatalog(RYZEN_OFFERS, 2)
    fixture = HandlerFixture(offer_catalog=catalog)

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), useful_extras=(PASTA_ITEM,)))

    assert catalog.asked_for == [frozenset({ProductId("ryzen-5-7600"), ProductId("pasta")})]
    plan = fixture.saved_plan(result)
    assert plan.listings_awaiting_review == 2
    without_reviews = HandlerFixture()
    other = without_reviews.saved_plan(without_reviews.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,))))
    assert other.listings_awaiting_review == 0
    assert (plan.source_orders, plan.real_total) == (other.source_orders, other.real_total)


def test_the_review_count_is_saved_when_nothing_can_be_bought() -> None:
    fixture = HandlerFixture(offer_catalog=ReviewCountCatalog((), 1))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    plan = assert_an_empty_plan_is_saved_without_solving(fixture, result)
    assert (plan.listings_awaiting_review, reasons_of(plan)) == (1, [(1, UnfulfillableReason.NO_OFFERS, None)])


DEADLINE = date(2027, 1, 15)
ON_TIME_KABUM, LATE_PICHAU = (
    replace(RYZEN_OFFERS[0], expected_arrival=DEADLINE),
    replace(RYZEN_OFFERS[1], expected_arrival=date(2027, 1, 18)),
)
ALL_ON_TIME = tuple(replace(offer, expected_arrival=DEADLINE) for offer in RYZEN_OFFERS)


@pytest.mark.parametrize("mode", ["purchase", "quote"])
@pytest.mark.parametrize(
    ("offers", "deadline", "deadline_met"),
    [
        (ALL_ON_TIME, DEADLINE, True),
        ((ON_TIME_KABUM, LATE_PICHAU), DEADLINE, False),
        ((ON_TIME_KABUM, LATE_PICHAU), None, None),
    ],
    ids=["met", "missed", "no deadline"],
)
def test_the_deadline_reaches_the_list_the_problem_and_the_plan(
    mode: Literal["purchase", "quote"], offers: tuple[Offer, ...], deadline: date | None, deadline_met: bool | None
) -> None:
    fixture = HandlerFixture(offers=offers)

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), mode, deadline=deadline))

    assert isinstance(result, Ok)
    [shopping_list] = fixture.shopping_lists.added
    [(problem, _)] = fixture.solver.received
    buy_plan = fixture.buy_plans.get(BuyPlanId(result.value.buy_plan_id))
    assert buy_plan is not None
    assert (shopping_list.deadline, problem.deadline, buy_plan.deadline) == (deadline, deadline, deadline)
    assert result.value.deadline_met is buy_plan.deadline_met is deadline_met


def test_a_command_has_no_deadline_by_default() -> None:
    assert CreateBuyPlan("Ryzen split", (RYZEN_LINE,)).deadline is None


def test_only_undated_offers_give_a_list_with_a_deadline_an_empty_plan_that_says_so() -> None:
    fixture = HandlerFixture()

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE, B650_LINE), deadline=DEADLINE))

    plan = assert_an_empty_plan_is_saved_without_solving(fixture, result)
    assert plan.deadline == DEADLINE
    assert reasons_of(plan) == [
        (1, UnfulfillableReason.ONLY_UNDATED_OFFERS, None),
        (2, UnfulfillableReason.NO_OFFERS, None),
    ]


def test_undated_stock_does_not_count_towards_the_available_units_of_a_list_with_a_deadline() -> None:
    fixture = HandlerFixture(offers=(ON_TIME_KABUM, RYZEN_OFFERS[1]))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), deadline=DEADLINE))

    plan = assert_an_empty_plan_is_saved_without_solving(fixture, result)
    assert reasons_of(plan) == [(1, UnfulfillableReason.INSUFFICIENT_STOCK, 2)]


def test_a_late_only_source_without_a_shipping_fee_is_named() -> None:
    fixture = HandlerFixture(offers=(ON_TIME_KABUM, LATE_PICHAU), shipping_rules=(ShippingRule(KABUM, Money.zero()),))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,), deadline=DEADLINE))

    assert result == Err(MissingShippingFees(("Pichau",)))
    assert fixture.nothing_persisted()


# Lines given by identifiers (M2-10)

RYZEN_ITEM = ItemIdentifiers(ean="0730143314442", brand="AMD", model="Ryzen 5 7600")
RYZEN_BY_CODE = ShoppingListLine("Ryzen 5 7600", 3, refs=("ref-a",), accepted_items=(RYZEN_ITEM,))
GPU_ITEMS = (ItemIdentifiers(ean="4711081234562"), ItemIdentifiers(brand="Asus", mpn="TUF-1"))
GPU_BY_CODE = ShoppingListLine("RTX 4070", 1, refs=("ref-gpu",), accepted_items=GPU_ITEMS)
RYZEN_FOUND = LineProducts(("ryzen-5-7600",), ignored_codes=("123",))
GPU_REJECTED = LineProducts(
    rejection=LineRejection.IDENTIFIER_CONFLICT, rejection_detail="item 1: two products", ignored_codes=("9",)
)


def test_a_line_given_by_identifiers_is_planned_with_its_resolved_products() -> None:
    found = LineProducts(("ryzen-5-7600", "ryzen-5-7600x"), created_product_ids=("ryzen-5-7600x",))
    fixture = HandlerFixture(resolved_lines=(found,))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_BY_CODE,)))

    plan = fixture.saved_plan(result)
    assert isinstance(result, Ok)
    assert fixture.resolver.received == [((RYZEN_ITEM,),)]
    assert (plan.is_complete, result.value.real_total) == (True, Money.of("3177.00"))
    [line] = fixture.shopping_lists.added[0].lines
    assert line.accepted_products == (ProductId("ryzen-5-7600"), ProductId("ryzen-5-7600x"))
    assert (line.refs, line.rejection) == (("ref-a",), None)
    assert result.value.line_resolutions == (
        LineResolution(1, ("ryzen-5-7600", "ryzen-5-7600x"), ("ryzen-5-7600x",), None, None, ()),
    )


def test_lines_by_product_id_are_never_resolved() -> None:
    fixture = HandlerFixture()

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    assert isinstance(result, Ok)
    assert result.value.line_resolutions == ()
    assert fixture.resolver.received == []


def test_one_request_may_mix_both_kinds_and_a_rejected_line_does_not_stop_the_others() -> None:
    allocations = tuple(replace(allocation, line_number=3) for allocation in RYZEN_SPLIT.allocations)
    fixture = HandlerFixture(
        solver_outcome=Ok(PlanSolution(allocations, proven_optimal=True)), resolved_lines=(GPU_REJECTED, RYZEN_FOUND)
    )

    result = fixture.handler.handle(CreateBuyPlan("Mixed", (B650_LINE, GPU_BY_CODE, RYZEN_BY_CODE)))

    plan = fixture.saved_plan(result)
    assert isinstance(result, Ok)
    assert fixture.resolver.received == [(GPU_ITEMS, (RYZEN_ITEM,))]
    assert reasons_of(plan) == [
        (1, UnfulfillableReason.NO_OFFERS, None),
        (2, UnfulfillableReason.IDENTIFIER_CONFLICT, None),
    ]
    rejected = plan.unfulfillable_lines[1]
    assert (rejected.label, rejected.quantity, rejected.refs) == ("RTX 4070", Quantity(1), ("ref-gpu",))
    assert (result.value.is_complete, result.value.real_total) == (False, Money.of("3177.00"))
    assert {item.line_number for order in plan.source_orders for item in order.items} == {3}
    assert result.value.line_resolutions == (
        LineResolution(2, (), (), "identifier_conflict", "item 1: two products", ("9",)),
        LineResolution(3, ("ryzen-5-7600",), (), None, None, ("123",)),
    )


def test_a_list_with_every_line_rejected_is_saved_as_an_empty_plan() -> None:
    ambiguous = LineProducts(rejection=LineRejection.AMBIGUOUS_MODEL, rejection_detail="two")
    fixture = HandlerFixture(resolved_lines=(GPU_REJECTED, ambiguous))

    result = fixture.handler.handle(CreateBuyPlan("Rejected", (GPU_BY_CODE, RYZEN_BY_CODE)))

    plan = assert_an_empty_plan_is_saved_without_solving(fixture, result)
    assert [reason for _, reason, _ in reasons_of(plan)] == [
        UnfulfillableReason.IDENTIFIER_CONFLICT,
        UnfulfillableReason.AMBIGUOUS_MODEL,
    ]


@pytest.mark.parametrize(
    "invalid",
    [
        CreateBuyPlan(" ", (RYZEN_BY_CODE,)),
        CreateBuyPlan("List", (replace(RYZEN_BY_CODE, label=" "),)),
        CreateBuyPlan("List", (replace(RYZEN_BY_CODE, quantity=0),)),
        CreateBuyPlan("List", (replace(RYZEN_BY_CODE, extra_units_cap=-1),)),
        CreateBuyPlan("List", (RYZEN_BY_CODE,), useful_extras=(UsefulExtraItem("Pasta", ()),)),
        CreateBuyPlan("List", (RYZEN_BY_CODE, replace(B650_LINE, accepted_products=()))),
        CreateBuyPlan("List", (replace(RYZEN_BY_CODE, accepted_products=("ryzen-5-7600",)),)),
    ],
    ids=["name", "label", "quantity", "cap", "useful extra", "neither", "both"],
)
def test_nothing_is_resolved_when_the_request_is_invalid(invalid: CreateBuyPlan) -> None:
    fixture = HandlerFixture(resolved_lines=(RYZEN_FOUND,))

    result = fixture.handler.handle(invalid)

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidShoppingList)
    assert len(result.error.problems) == 1
    assert fixture.resolver.received == []
    assert fixture.nothing_persisted()


def test_nothing_is_saved_when_planning_fails_after_the_resolution() -> None:
    fixture = HandlerFixture(shipping_rules=(), resolved_lines=(RYZEN_FOUND,))

    result = fixture.handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_BY_CODE,)))

    assert result == Err(MissingShippingFees(("Kabum", "Pichau")))
    assert len(fixture.resolver.received) == 1
    assert fixture.nothing_persisted()


class RecordingCouponCatalog(InMemoryCouponCatalog):
    def __init__(self) -> None:
        super().__init__()
        self.asked_at: list[datetime] = []

    def coupons_for(self, order_groups: frozenset[OrderGroup], at: datetime) -> tuple[Coupon, ...]:
        self.asked_at.append(at)
        return super().coupons_for(order_groups, at)


def test_the_coupon_catalog_is_asked_at_the_planning_instant() -> None:
    fixture = HandlerFixture()
    catalog = RecordingCouponCatalog()
    handler = CreateBuyPlanHandler(
        fixture.shopping_lists,
        fixture.buy_plans,
        InMemoryOfferCatalog(RYZEN_OFFERS, FREE_SHIPPING, (), ()),
        catalog,
        InMemoryCashbackCatalog(()),
        fixture.solver,
        fixture.resolver,
        FakeClock(NOW),
    )

    handler.handle(CreateBuyPlan("Ryzen split", (RYZEN_LINE,)))

    assert catalog.asked_at == [NOW]
