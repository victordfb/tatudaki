from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.application.handlers.get_plan_handler import GetPlanHandler
from cava.core.planning.application.handlers.list_plans_handler import ListPlansHandler
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.list_plans import ListPlans
from cava.core.planning.domain.baselines import SingleStoreBaseline
from cava.core.planning.domain.buy_plan import (
    AppliedCoupon,
    BuyPlan,
    BuyPlanId,
    CouponOutcome,
    ExtraItem,
    PlannedItem,
    SourceOrder,
)
from cava.core.planning.domain.cashback import CashbackKind, EarnedCashback
from cava.core.planning.domain.coupon import CouponCode
from cava.core.planning.domain.offer import OfferId, ShippingBasis
from cava.core.planning.domain.plan_problem import UnfulfillableLine, UnfulfillableReason
from cava.core.planning.domain.shopping_list import LineDraft, ShoppingList, ShoppingListId
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, PlanningMode, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.sqlite_buy_plan_repository import SqliteBuyPlanRepository
from cava.core.planning.infrastructure.persistence.sqlite_shopping_list_repository import SqliteShoppingListRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 14, 0, tzinfo=BUSINESS_TIME_ZONE)
KABUM = OrderGroup("Kabum")
MERCADO_LIVRE_XYZ = OrderGroup("Mercado Livre", "XYZ")
MELIUZ_CASHBACK = EarnedCashback("Méliuz", CashbackKind.PORTAL, Money.of("50.00"))
KABUM_PROGRAM_CASHBACK = EarnedCashback("Kabum", CashbackKind.SOURCE_PROGRAM, Money.of("29.98"))


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def saved_shopping_list(engine: Engine) -> ShoppingList:
    created = ShoppingList.create(
        ShoppingListId.new(),
        "Ryzen split",
        PlanningMode.PURCHASE,
        [
            LineDraft("Ryzen 5 7600", 3, ("ryzen-5-7600",), False, ("quote-17",)),
            LineDraft("B650 board", 1, ("asus-b650",), False, ()),
        ],
        NOW,
    )
    assert isinstance(created, Ok)
    SqliteShoppingListRepository(engine).add(created.value)
    return created.value


def an_item(
    line_number: int, offer_id: str, product: str, method: PaymentMethod, units: int, unit_price: str
) -> PlannedItem:
    return PlannedItem(
        line_number=line_number,
        line_label=f"line {line_number}",
        product_id=ProductId(product),
        offer_id=OfferId(offer_id),
        payment_method=method,
        quantity=Quantity(units),
        unit_price=Money.of(unit_price),
        refs=("quote-17",) if line_number == 1 else (),
    )


def a_buy_plan(shopping_list_id: ShoppingListId, created_at: datetime = NOW) -> BuyPlan:
    return BuyPlan(
        buy_plan_id=BuyPlanId.new(),
        shopping_list_id=shopping_list_id,
        created_at=created_at,
        source_orders=(
            SourceOrder(
                order_group=KABUM,
                items=(
                    an_item(1, "kabum-ryzen-5-7600", "ryzen-5-7600", PaymentMethod.CARD, 2, "1049.00"),
                    an_item(2, "kabum-asus-b650", "asus-b650", PaymentMethod.CARD, 1, "899.90"),
                ),
                shipping=Money.of("0.00"),
            ),
            SourceOrder(
                order_group=MERCADO_LIVRE_XYZ,
                items=(an_item(1, "ml-xyz-ryzen-5-7600", "ryzen-5-7600", PaymentMethod.PIX, 1, "1079.00"),),
                shipping=Money.of("29.90"),
            ),
        ),
    )


def test_a_saved_buy_plan_is_read_back_unchanged(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded == buy_plan
    assert loaded is not None
    assert [order.order_group for order in loaded.source_orders] == [KABUM, MERCADO_LIVRE_XYZ]
    assert loaded.source_orders[0].order_group.seller is None
    assert [item.offer_id.value for item in loaded.source_orders[0].items] == [
        "kabum-ryzen-5-7600",
        "kabum-asus-b650",
    ]
    assert loaded.source_orders[1].payment_method is PaymentMethod.PIX
    assert loaded.source_orders[0].items[0].refs == ("quote-17",)


def a_buy_plan_with_two_coupons_on_its_first_order(shopping_list_id: ShoppingListId) -> BuyPlan:
    buy_plan = a_buy_plan(shopping_list_id)
    kabum_order, mercado_livre_order = buy_plan.source_orders
    coupons = (
        AppliedCoupon(CouponCode("TATU10"), Money.of("100.00")),
        AppliedCoupon(CouponCode("KABUM50"), Money.of("50.05")),
    )
    return replace(buy_plan, source_orders=(replace(kabum_order, coupons=coupons), mercado_livre_order))


def test_applied_coupons_are_read_back_in_order_on_their_own_source_order(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan_with_two_coupons_on_its_first_order(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded == buy_plan
    assert loaded is not None
    assert [coupon.code.value for coupon in loaded.source_orders[0].coupons] == ["TATU10", "KABUM50"]
    assert loaded.source_orders[1].coupons == ()


def test_the_loaded_discount_and_totals_include_the_applied_coupons(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan_with_two_coupons_on_its_first_order(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded is not None
    assert loaded.source_orders[0].discount == Money.of("150.05")
    assert loaded.source_orders[0].total == Money.of("2847.85")
    assert loaded.source_orders[1].discount == Money.of("0.00")
    assert loaded.pay_now == Money.of("3956.75")


def a_buy_plan_with_a_free_shipping_coupon_and_an_optimistic_outcome_on_its_second_order(
    shopping_list_id: ShoppingListId,
) -> BuyPlan:
    buy_plan = a_buy_plan(shopping_list_id)
    kabum_order, mercado_livre_order = buy_plan.source_orders
    mercado_livre_order = replace(
        mercado_livre_order,
        shipping=Money.zero(),
        free_shipping_coupon=CouponCode("FRETEGRATIS"),
        optimistic_outcome=CouponOutcome(
            shipping=Money.zero(),
            coupons=(
                AppliedCoupon(CouponCode("MELI50"), Money.of("50.00")),
                AppliedCoupon(CouponCode("XYZ5"), Money.of("53.95")),
            ),
            free_shipping_coupon=CouponCode("FRETEGRATIS"),
        ),
    )
    return replace(buy_plan, source_orders=(kabum_order, mercado_livre_order))


def test_free_shipping_coupons_and_optimistic_outcomes_are_read_back_on_their_own_source_order(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan_with_a_free_shipping_coupon_and_an_optimistic_outcome_on_its_second_order(
        saved_shopping_list.shopping_list_id
    )

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded == buy_plan
    assert loaded is not None
    kabum_order, mercado_livre_order = loaded.source_orders
    assert (kabum_order.free_shipping_coupon, kabum_order.optimistic_outcome) == (None, None)
    assert mercado_livre_order.free_shipping_coupon == CouponCode("FRETEGRATIS")
    assert mercado_livre_order.optimistic_outcome is not None
    assert [coupon.code.value for coupon in mercado_livre_order.optimistic_outcome.coupons] == ["MELI50", "XYZ5"]
    assert mercado_livre_order.optimistic_outcome.free_shipping_coupon == CouponCode("FRETEGRATIS")
    assert mercado_livre_order.coupons == ()


def test_an_optimistic_outcome_without_a_free_shipping_coupon_is_read_back_unchanged(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = buy_plan.source_orders
    optimistic_outcome = CouponOutcome(Money.of("29.90"), (AppliedCoupon(CouponCode("MELI50"), Money.of("50.00")),))
    buy_plan = replace(
        buy_plan, source_orders=(kabum_order, replace(mercado_livre_order, optimistic_outcome=optimistic_outcome))
    )

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded == buy_plan
    assert loaded is not None
    assert loaded.source_orders[1].optimistic_outcome == optimistic_outcome


def test_a_plan_without_free_shipping_coupons_or_optimistic_outcomes_loads_none_for_both(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded is not None
    assert [(order.free_shipping_coupon, order.optimistic_outcome) for order in loaded.source_orders] == [
        (None, None),
        (None, None),
    ]
    assert loaded.optimistic_pay_now == loaded.pay_now


def test_the_optimistic_pay_now_survives_the_round_trip(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan_with_a_free_shipping_coupon_and_an_optimistic_outcome_on_its_second_order(
        saved_shopping_list.shopping_list_id
    )

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded is not None
    assert loaded.pay_now == Money.of("4076.90")
    assert loaded.optimistic_pay_now == Money.of("3972.95")


def a_buy_plan_with_cashback_on_both_orders(shopping_list_id: ShoppingListId) -> BuyPlan:
    buy_plan = a_buy_plan(shopping_list_id)
    kabum_order, mercado_livre_order = buy_plan.source_orders
    kabum_order = replace(kabum_order, earned_cashback=(MELIUZ_CASHBACK, KABUM_PROGRAM_CASHBACK))
    mercado_livre_order = replace(
        mercado_livre_order,
        optimistic_outcome=CouponOutcome(
            shipping=Money.of("29.90"),
            coupons=(AppliedCoupon(CouponCode("MELI50"), Money.of("50.00")),),
            earned_cashback=(EarnedCashback("Méliuz", CashbackKind.PORTAL, Money.of("30.87")),),
        ),
    )
    return replace(buy_plan, source_orders=(kabum_order, mercado_livre_order))


def test_primary_and_optimistic_cashback_are_read_back_in_order_on_their_own_source_order(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan_with_cashback_on_both_orders(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded == buy_plan
    assert loaded is not None
    kabum_order, mercado_livre_order = loaded.source_orders
    assert kabum_order.earned_cashback == (MELIUZ_CASHBACK, KABUM_PROGRAM_CASHBACK)
    assert kabum_order.optimistic_outcome is None
    assert mercado_livre_order.earned_cashback == ()
    assert mercado_livre_order.optimistic_outcome is not None
    assert mercado_livre_order.optimistic_outcome.earned_cashback == (
        EarnedCashback("Méliuz", CashbackKind.PORTAL, Money.of("30.87")),
    )
    assert (loaded.cashback, loaded.real_total) == (Money.of("79.98"), Money.of("4026.82"))
    assert (loaded.optimistic_cashback, loaded.optimistic_real_total) == (Money.of("110.85"), Money.of("3945.95"))


def test_an_order_without_cashback_loads_none_and_its_real_total_is_its_total(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded is not None
    assert [order.earned_cashback for order in loaded.source_orders] == [(), ()]
    assert loaded.real_total == loaded.pay_now == Money.of("4106.80")


def test_an_optimistic_outcome_that_differs_only_in_cashback_is_read_back_unchanged(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = buy_plan.source_orders
    optimistic_outcome = CouponOutcome(
        Money.of("0.00"), (), None, earned_cashback=(MELIUZ_CASHBACK, KABUM_PROGRAM_CASHBACK)
    )
    kabum_order = replace(kabum_order, earned_cashback=(MELIUZ_CASHBACK,), optimistic_outcome=optimistic_outcome)
    buy_plan = replace(buy_plan, source_orders=(kabum_order, mercado_livre_order))

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded == buy_plan
    assert loaded is not None
    assert loaded.source_orders[0].optimistic_outcome == optimistic_outcome
    assert loaded.source_orders[0].earned_cashback == (MELIUZ_CASHBACK,)


def test_each_loaded_order_is_paid_with_the_method_of_its_items(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded is not None
    assert [order.payment_method for order in loaded.source_orders] == [PaymentMethod.CARD, PaymentMethod.PIX]


def test_money_comes_back_exact(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded is not None
    assert loaded.source_orders[0].items[0].unit_price.amount == Decimal("1049.00")
    assert loaded.source_orders[1].shipping.amount == Decimal("29.90")
    assert loaded.pay_now == Money.of("4106.80")


def test_an_unknown_buy_plan_is_none(engine: Engine) -> None:
    assert SqliteBuyPlanRepository(engine).get(BuyPlanId.new()) is None


def test_plans_are_listed_newest_first(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    repository = SqliteBuyPlanRepository(engine)
    oldest = a_buy_plan(saved_shopping_list.shopping_list_id, NOW)
    newest = a_buy_plan(saved_shopping_list.shopping_list_id, NOW + timedelta(hours=2))
    middle = a_buy_plan(saved_shopping_list.shopping_list_id, NOW + timedelta(seconds=1, microseconds=500))
    for buy_plan in (oldest, newest, middle):
        repository.add(buy_plan)

    listed = repository.list_all()

    assert [plan.buy_plan_id for plan in listed] == [newest.buy_plan_id, middle.buy_plan_id, oldest.buy_plan_id]
    assert listed[0] == newest


def test_plans_created_at_the_same_instant_are_listed_by_descending_id(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    first = a_buy_plan(saved_shopping_list.shopping_list_id)
    second = a_buy_plan(saved_shopping_list.shopping_list_id)
    repository.add(first)
    repository.add(second)

    listed = repository.list_all()

    assert [plan.buy_plan_id for plan in listed] == sorted(
        [first.buy_plan_id, second.buy_plan_id], key=lambda buy_plan_id: str(buy_plan_id.value), reverse=True
    )


def test_a_plan_of_an_unsaved_shopping_list_is_rejected_by_the_database(engine: Engine) -> None:
    repository = SqliteBuyPlanRepository(engine)

    with pytest.raises(IntegrityError):
        repository.add(a_buy_plan(ShoppingListId.new()))

    assert repository.list_all() == ()


def an_extra(line_number: int | None, label: str, offer_id: str, method: PaymentMethod, price: str) -> ExtraItem:
    return ExtraItem(line_number, label, ProductId(offer_id), OfferId(offer_id), method, Quantity(1), Money.of(price))


def test_both_kinds_of_extra_are_read_back_in_order_on_their_own_source_order(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    buy_plan = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = buy_plan.source_orders
    kabum_extras = (
        an_extra(2, "line 2", "kabum-asus-b650", PaymentMethod.CARD, "899.90"),
        an_extra(None, "Pasta térmica", "kabum-pasta", PaymentMethod.CARD, "25.05"),
    )
    mercado_livre_extras = (an_extra(None, "Cabo", "ml-cabo", PaymentMethod.PIX, "9.99"),)
    buy_plan = replace(
        buy_plan,
        source_orders=(
            replace(kabum_order, extras=kabum_extras),
            replace(mercado_livre_order, extras=mercado_livre_extras),
        ),
    )

    repository.add(buy_plan)
    loaded = repository.get(buy_plan.buy_plan_id)

    assert loaded == buy_plan
    assert loaded is not None
    assert [order.extras for order in loaded.source_orders] == [kabum_extras, mercado_livre_extras]
    assert loaded.pay_now == a_buy_plan(saved_shopping_list.shopping_list_id).pay_now + Money.of("934.94")


def test_an_order_holding_only_extras_is_read_back_unchanged(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    repository = SqliteBuyPlanRepository(engine)
    extra = an_extra(None, "Pasta térmica", "kabum-pasta", PaymentMethod.CARD, "25.00")
    order = SourceOrder(KABUM, (), Money.zero(), extras=(extra,))
    buy_plan = BuyPlan(BuyPlanId.new(), saved_shopping_list.shopping_list_id, NOW, (order,))

    repository.add(buy_plan)

    assert repository.get(buy_plan.buy_plan_id) == buy_plan


@pytest.mark.parametrize(
    ("data_as_of", "uses_stale_data"),
    [
        (datetime(2026, 12, 19, 9, 0, 30, 123456, tzinfo=BUSINESS_TIME_ZONE), True),
        (NOW, False),
        (None, False),
    ],
    ids=["stale", "fresh", "unknown age"],
)
def test_the_stale_flag_and_the_as_of_are_the_same_after_saving_in_both_queries(
    engine: Engine, saved_shopping_list: ShoppingList, data_as_of: datetime | None, uses_stale_data: bool
) -> None:
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    buy_plan = replace(
        a_buy_plan(saved_shopping_list.shopping_list_id), data_as_of=data_as_of, uses_stale_data=uses_stale_data
    )

    buy_plans.add(buy_plan)

    assert buy_plans.get(buy_plan.buy_plan_id) == buy_plan
    view = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan.buy_plan_id.value))
    assert isinstance(view, Ok)
    assert (view.value.data_as_of, view.value.uses_stale_data) == (data_as_of, uses_stale_data)
    summaries = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())
    assert isinstance(summaries, Ok)
    [summary] = summaries.value
    assert (summary.data_as_of, summary.uses_stale_data) == (data_as_of, uses_stale_data)


@pytest.mark.parametrize(
    ("deadline", "deadline_met", "expected_late"),
    [
        (date(2026, 12, 30), False, [("ml-xyz-ryzen-5-7600", 1, 3), ("kabum-pasta", 1, 1)]),
        (date(2027, 1, 2), True, []),
        (None, None, []),
    ],
    ids=["missed", "met", "no deadline"],
)
def test_the_deadline_the_late_items_and_the_arrivals_are_the_same_after_saving(
    engine: Engine,
    saved_shopping_list: ShoppingList,
    deadline: date | None,
    deadline_met: bool | None,
    expected_late: list[tuple[str, int, int]],
) -> None:
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    undated = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = undated.source_orders
    on_time, one_day_later, in_january = date(2026, 12, 29), date(2026, 12, 31), date(2027, 1, 2)
    pasta = replace(
        an_extra(None, "Pasta térmica", "kabum-pasta", PaymentMethod.CARD, "25.00"), expected_arrival=one_day_later
    )
    kabum_items = tuple(replace(item, expected_arrival=on_time) for item in kabum_order.items)
    mercado_livre_items = tuple(replace(item, expected_arrival=in_january) for item in mercado_livre_order.items)
    buy_plan = replace(
        undated,
        source_orders=(
            replace(kabum_order, items=kabum_items, extras=(pasta,)),
            replace(mercado_livre_order, items=mercado_livre_items),
        ),
        deadline=deadline,
    )

    buy_plans.add(buy_plan)

    assert buy_plans.get(buy_plan.buy_plan_id) == buy_plan
    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan.buy_plan_id.value))
    assert isinstance(result, Ok)
    view = result.value
    assert (view.deadline, view.deadline_met) == (deadline, deadline_met)
    assert [(late.offer_id, late.quantity, late.days_late) for late in view.late_items] == expected_late
    kabum, mercado_livre = view.source_orders
    assert [item.expected_arrival for item in kabum.items] == [on_time, on_time]
    assert [extra.expected_arrival for extra in kabum.extras] == [one_day_later]
    assert [item.expected_arrival for item in mercado_livre.items] == [in_january]
    summaries = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())
    assert isinstance(summaries, Ok)
    [summary] = summaries.value
    assert (summary.deadline, summary.deadline_met) == (deadline, deadline_met)


RTX = UnfulfillableLine(
    3, "RTX 5070", Quantity(3), UnfulfillableReason.INSUFFICIENT_STOCK, ("TDK-000101", "TDK-000104"), 2
)
OTHER_REASONS = tuple(
    UnfulfillableLine(number, f"line {number}", Quantity(1), reason, ())
    for number, reason in enumerate(
        (reason for reason in UnfulfillableReason if reason is not UnfulfillableReason.INSUFFICIENT_STOCK), start=10
    )
)


def with_quality(plan: BuyPlan, case: str) -> BuyPlan:
    cheapest = Money.of("4500.10")
    if case == "complete":
        kabum_alone = SingleStoreBaseline(KABUM, Money.of("4400.00"))
        return replace(plan, proven_optimal=True, single_store=kabum_alone, cheapest_per_item_total=cheapest)
    if case == "incomplete":
        seller_alone = SingleStoreBaseline(MERCADO_LIVRE_XYZ, Money.of("4400.05"))
        return replace(
            plan,
            proven_optimal=False,
            single_store=seller_alone,
            cheapest_per_item_total=cheapest,
            unfulfillable_lines=(RTX, *OTHER_REASONS),
        )
    return replace(
        plan,
        source_orders=(),
        proven_optimal=True,
        cheapest_per_item_total=Money.zero(),
        unfulfillable_lines=(replace(RTX, line_number=1), *OTHER_REASONS),
    )


@pytest.mark.parametrize("case", ["complete", "incomplete", "empty"])
def test_the_plan_quality_is_the_same_after_saving_in_both_queries(
    engine: Engine, saved_shopping_list: ShoppingList, case: str
) -> None:
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    plan = with_quality(a_buy_plan(saved_shopping_list.shopping_list_id), case)
    untouched = a_buy_plan(saved_shopping_list.shopping_list_id, NOW - timedelta(hours=1))
    buy_plans.add(untouched)

    buy_plans.add(plan)

    assert buy_plans.get(plan.buy_plan_id) == plan
    assert buy_plans.get(untouched.buy_plan_id) == untouched
    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(plan.buy_plan_id.value))
    assert isinstance(result, Ok)
    view = result.value
    assert (view.is_complete, view.proven_optimal) == (plan.is_complete, plan.proven_optimal)
    assert [(line.line_number, line.reason, line.available_units, line.refs) for line in view.unfulfillable_lines] == [
        (line.line_number, line.reason.value, line.available_units, line.refs) for line in plan.unfulfillable_lines
    ]
    assert (None if view.single_store is None else view.single_store.total) == (
        None if plan.single_store is None else plan.single_store.total
    )
    assert view.cheapest_per_item is not None
    assert view.cheapest_per_item.total == plan.cheapest_per_item_total
    summaries = ListPlansHandler(buy_plans, shopping_lists).handle(ListPlans())
    assert isinstance(summaries, Ok)
    assert [(each.is_complete, each.proven_optimal) for each in summaries.value] == [
        (plan.is_complete, plan.proven_optimal),
        (True, None),
    ]


def test_unfulfillable_lines_are_read_back_by_line_number(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    repository = SqliteBuyPlanRepository(engine)
    plan = a_buy_plan(saved_shopping_list.shopping_list_id)

    repository.add(replace(plan, unfulfillable_lines=(*reversed(OTHER_REASONS), RTX)))
    loaded = repository.get(plan.buy_plan_id)

    assert loaded is not None
    assert loaded.unfulfillable_lines == (RTX, *OTHER_REASONS)


@pytest.mark.parametrize("count", [None, 0, 2])
def test_the_review_count_is_read_back_unchanged(
    engine: Engine, saved_shopping_list: ShoppingList, count: int | None
) -> None:
    repository = SqliteBuyPlanRepository(engine)
    plan = replace(a_buy_plan(saved_shopping_list.shopping_list_id), listings_awaiting_review=count)

    repository.add(plan)
    loaded = repository.get(plan.buy_plan_id)

    assert loaded == plan
    assert loaded is not None
    assert loaded.listings_awaiting_review == count


@pytest.mark.parametrize("basis", [*ShippingBasis, None], ids=lambda basis: str(basis))
def test_the_shipping_basis_of_each_order_is_read_back_unchanged(
    engine: Engine, saved_shopping_list: ShoppingList, basis: ShippingBasis | None
) -> None:
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    plan = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = plan.source_orders
    buy_plan = replace(
        plan,
        source_orders=(
            replace(kabum_order, shipping_basis=basis),
            replace(mercado_livre_order, shipping_basis=ShippingBasis.RULE),
        ),
    )

    buy_plans.add(buy_plan)

    assert buy_plans.get(buy_plan.buy_plan_id) == buy_plan
    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan.buy_plan_id.value))
    assert isinstance(result, Ok)
    assert [order.shipping_basis for order in result.value.source_orders] == [
        None if basis is None else basis.value,
        "rule",
    ]


def test_an_order_that_ships_free_still_shows_its_basis(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    plan = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = plan.source_orders
    assert kabum_order.shipping == Money.zero()
    buy_plan = replace(
        plan, source_orders=(replace(kabum_order, shipping_basis=ShippingBasis.ESTIMATE), mercado_livre_order)
    )

    buy_plans.add(buy_plan)

    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan.buy_plan_id.value))
    assert isinstance(result, Ok)
    assert [(order.shipping.amount, order.shipping_basis) for order in result.value.source_orders] == [
        (Money.zero().amount, "estimate"),
        (Money.of("29.90").amount, None),
    ]


def test_the_estimated_mark_of_items_and_extras_is_read_back_unchanged(
    engine: Engine, saved_shopping_list: ShoppingList
) -> None:
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    plan = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = plan.source_orders
    arrival = date(2026, 12, 30)
    first, second = kabum_order.items
    marked = replace(first, expected_arrival=arrival, arrival_is_estimated=True)
    unmarked = replace(second, expected_arrival=arrival)
    estimated_extra = replace(
        an_extra(None, "Pasta térmica", "kabum-pasta", PaymentMethod.CARD, "25.00"),
        expected_arrival=arrival,
        arrival_is_estimated=True,
    )
    quoted_extra = replace(an_extra(None, "Cabo", "kabum-cabo", PaymentMethod.CARD, "10.00"), expected_arrival=arrival)
    buy_plan = replace(
        plan,
        source_orders=(
            replace(kabum_order, items=(marked, unmarked), extras=(estimated_extra, quoted_extra)),
            mercado_livre_order,
        ),
    )

    buy_plans.add(buy_plan)

    assert buy_plans.get(buy_plan.buy_plan_id) == buy_plan
    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan.buy_plan_id.value))
    assert isinstance(result, Ok)
    kabum, mercado_livre = result.value.source_orders
    assert [item.arrival_is_estimated for item in kabum.items] == [True, False]
    assert [extra.arrival_is_estimated for extra in kabum.extras] == [True, False]
    assert [item.arrival_is_estimated for item in mercado_livre.items] == [False]


def test_a_late_item_keeps_its_estimated_mark_in_the_view(engine: Engine, saved_shopping_list: ShoppingList) -> None:
    buy_plans, shopping_lists = SqliteBuyPlanRepository(engine), SqliteShoppingListRepository(engine)
    plan = a_buy_plan(saved_shopping_list.shopping_list_id)
    kabum_order, mercado_livre_order = plan.source_orders
    items = tuple(
        replace(item, expected_arrival=date(2026, 12, 30), arrival_is_estimated=True) for item in kabum_order.items
    )
    buy_plan = replace(
        plan,
        source_orders=(
            replace(kabum_order, items=items),
            replace(
                mercado_livre_order,
                items=tuple(replace(item, expected_arrival=date(2026, 12, 28)) for item in mercado_livre_order.items),
            ),
        ),
        deadline=date(2026, 12, 29),
    )

    buy_plans.add(buy_plan)

    result = GetPlanHandler(buy_plans, shopping_lists).handle(GetPlan(buy_plan.buy_plan_id.value))
    assert isinstance(result, Ok)
    assert result.value.deadline_met is False
    assert result.value.late_items
    assert all(late.arrival_is_estimated and late.days_late == 1 for late in result.value.late_items)
