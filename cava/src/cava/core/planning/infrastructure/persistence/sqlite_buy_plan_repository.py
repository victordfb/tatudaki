import json
from collections import defaultdict
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, Table, insert, select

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
from cava.core.planning.domain.shopping_list import ShoppingListId
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.planning.infrastructure.persistence.tables import (
    buy_plans,
    optimistic_order_cashback,
    optimistic_order_coupons,
    order_cashback,
    order_coupons,
    order_extras,
    planned_items,
    source_orders,
    unfulfillable_lines,
)
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    money_to_text,
    optional_date_to_text,
    text_to_instant,
    text_to_money,
    text_to_optional_date,
)


class SqliteBuyPlanRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, buy_plan: BuyPlan) -> None:
        buy_plan_id = str(buy_plan.buy_plan_id.value)
        single_store = buy_plan.single_store
        numbered_orders = list(enumerate(buy_plan.source_orders, start=1))
        with self._engine.begin() as connection:
            connection.execute(
                insert(buy_plans).values(
                    id=buy_plan_id,
                    shopping_list_id=str(buy_plan.shopping_list_id.value),
                    created_at=instant_to_text(buy_plan.created_at),
                    data_as_of=None if buy_plan.data_as_of is None else instant_to_text(buy_plan.data_as_of),
                    uses_stale_data=buy_plan.uses_stale_data,
                    deadline=optional_date_to_text(buy_plan.deadline),
                    proven_optimal=buy_plan.proven_optimal,
                    single_store_source=None if single_store is None else single_store.order_group.source,
                    single_store_seller=None if single_store is None else single_store.order_group.seller,
                    single_store_total=None if single_store is None else money_to_text(single_store.total),
                    cheapest_per_item_total=None
                    if buy_plan.cheapest_per_item_total is None
                    else money_to_text(buy_plan.cheapest_per_item_total),
                    listings_awaiting_review=buy_plan.listings_awaiting_review,
                    refresh_failed_sources=_names_to_text(buy_plan.refresh_failed_sources),
                    version_reasons=_names_to_text(buy_plan.version_reasons or None),
                )
            )
            _insert_unfulfillable_lines(connection, buy_plan_id, buy_plan.unfulfillable_lines)
            _insert_orders(connection, buy_plan_id, numbered_orders)
            _insert_items(connection, buy_plan_id, numbered_orders)
            _insert_extras(connection, buy_plan_id, numbered_orders)
            _insert_coupons(
                connection,
                order_coupons,
                buy_plan_id,
                [(order_number, source_order.coupons) for order_number, source_order in numbered_orders],
            )
            _insert_coupons(
                connection,
                optimistic_order_coupons,
                buy_plan_id,
                [
                    (order_number, source_order.optimistic_outcome.coupons)
                    for order_number, source_order in numbered_orders
                    if source_order.optimistic_outcome is not None
                ],
            )
            _insert_cashback(
                connection,
                order_cashback,
                buy_plan_id,
                [(order_number, source_order.earned_cashback) for order_number, source_order in numbered_orders],
            )
            _insert_cashback(
                connection,
                optimistic_order_cashback,
                buy_plan_id,
                [
                    (order_number, source_order.optimistic_outcome.earned_cashback)
                    for order_number, source_order in numbered_orders
                    if source_order.optimistic_outcome is not None
                ],
            )

    def get(self, buy_plan_id: BuyPlanId) -> BuyPlan | None:
        with self._engine.connect() as connection:
            plan_row = connection.execute(
                select(buy_plans).where(buy_plans.c.id == str(buy_plan_id.value))
            ).one_or_none()
            return None if plan_row is None else _load_buy_plan(connection, plan_row)

    def list_all(self) -> tuple[BuyPlan, ...]:
        with self._engine.connect() as connection:
            plan_rows = connection.execute(
                select(buy_plans).order_by(buy_plans.c.created_at.desc(), buy_plans.c.id.desc())
            ).all()
            return tuple(_load_buy_plan(connection, plan_row) for plan_row in plan_rows)

    def list_for(self, shopping_list_id: ShoppingListId) -> tuple[BuyPlan, ...]:
        with self._engine.connect() as connection:
            plan_rows = connection.execute(
                select(buy_plans)
                .where(buy_plans.c.shopping_list_id == str(shopping_list_id.value))
                .order_by(buy_plans.c.created_at.asc(), buy_plans.c.id.asc())
            ).all()
            return tuple(_load_buy_plan(connection, plan_row) for plan_row in plan_rows)


def _load_buy_plan(connection: Connection, plan_row: Row[Any]) -> BuyPlan:
    item_rows = connection.execute(
        select(planned_items)
        .where(planned_items.c.buy_plan_id == plan_row.id)
        .order_by(planned_items.c.order_number, planned_items.c.item_number)
    )
    items_by_order_number: defaultdict[int, list[PlannedItem]] = defaultdict(list)
    for item_row in item_rows:
        items_by_order_number[item_row.order_number].append(_planned_item_from(item_row))

    extra_rows = connection.execute(
        select(order_extras)
        .where(order_extras.c.buy_plan_id == plan_row.id)
        .order_by(order_extras.c.order_number, order_extras.c.extra_number)
    )
    extras_by_order_number: defaultdict[int, list[ExtraItem]] = defaultdict(list)
    for extra_row in extra_rows:
        extras_by_order_number[extra_row.order_number].append(_extra_item_from(extra_row))

    coupons_by_order_number = _coupons_by_order_number(connection, order_coupons, plan_row.id)
    optimistic_coupons_by_order_number = _coupons_by_order_number(connection, optimistic_order_coupons, plan_row.id)
    cashback_by_order_number = _cashback_by_order_number(connection, order_cashback, plan_row.id)
    optimistic_cashback_by_order_number = _cashback_by_order_number(connection, optimistic_order_cashback, plan_row.id)

    unfulfillable_rows = connection.execute(
        select(unfulfillable_lines)
        .where(unfulfillable_lines.c.buy_plan_id == plan_row.id)
        .order_by(unfulfillable_lines.c.line_number)
    )
    order_rows = connection.execute(
        select(source_orders).where(source_orders.c.buy_plan_id == plan_row.id).order_by(source_orders.c.order_number)
    )
    return BuyPlan(
        buy_plan_id=BuyPlanId(UUID(plan_row.id)),
        shopping_list_id=ShoppingListId(UUID(plan_row.shopping_list_id)),
        created_at=text_to_instant(plan_row.created_at),
        source_orders=tuple(
            SourceOrder(
                order_group=OrderGroup(order_row.source, order_row.seller),
                items=tuple(items_by_order_number[order_row.order_number]),
                shipping=text_to_money(order_row.shipping),
                coupons=tuple(coupons_by_order_number[order_row.order_number]),
                free_shipping_coupon=_code_of(order_row.free_shipping_coupon),
                optimistic_outcome=None
                if order_row.optimistic_shipping is None
                else CouponOutcome(
                    shipping=text_to_money(order_row.optimistic_shipping),
                    coupons=tuple(optimistic_coupons_by_order_number[order_row.order_number]),
                    free_shipping_coupon=_code_of(order_row.optimistic_free_shipping_coupon),
                    earned_cashback=tuple(optimistic_cashback_by_order_number[order_row.order_number]),
                ),
                earned_cashback=tuple(cashback_by_order_number[order_row.order_number]),
                extras=tuple(extras_by_order_number[order_row.order_number]),
                shipping_basis=None if order_row.shipping_basis is None else ShippingBasis(order_row.shipping_basis),
            )
            for order_row in order_rows
        ),
        data_as_of=None if plan_row.data_as_of is None else text_to_instant(plan_row.data_as_of),
        uses_stale_data=plan_row.uses_stale_data,
        deadline=text_to_optional_date(plan_row.deadline),
        unfulfillable_lines=tuple(_unfulfillable_line_from(line_row) for line_row in unfulfillable_rows),
        proven_optimal=plan_row.proven_optimal,
        single_store=None
        if plan_row.single_store_total is None
        else SingleStoreBaseline(
            OrderGroup(plan_row.single_store_source, plan_row.single_store_seller),
            text_to_money(plan_row.single_store_total),
        ),
        cheapest_per_item_total=None
        if plan_row.cheapest_per_item_total is None
        else text_to_money(plan_row.cheapest_per_item_total),
        listings_awaiting_review=plan_row.listings_awaiting_review,
        refresh_failed_sources=_text_to_names(plan_row.refresh_failed_sources),
        version_reasons=_text_to_names(plan_row.version_reasons) or (),
    )


def _names_to_text(names: tuple[str, ...] | None) -> str | None:
    return None if names is None else json.dumps(list(names))


def _text_to_names(text: str | None) -> tuple[str, ...] | None:
    return None if text is None else tuple(json.loads(text))


def _insert_unfulfillable_lines(connection: Connection, buy_plan_id: str, lines: tuple[UnfulfillableLine, ...]) -> None:
    line_rows = [
        {
            "buy_plan_id": buy_plan_id,
            "line_number": line.line_number,
            "label": line.label,
            "quantity": line.quantity.units,
            "reason": line.reason.value,
            "available_units": line.available_units,
            "refs": list(line.refs),
        }
        for line in lines
    ]
    if line_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(unfulfillable_lines), line_rows)


def _insert_orders(connection: Connection, buy_plan_id: str, numbered_orders: list[tuple[int, SourceOrder]]) -> None:
    order_rows = [
        {
            "buy_plan_id": buy_plan_id,
            "order_number": order_number,
            "source": source_order.order_group.source,
            "seller": source_order.order_group.seller,
            "shipping": money_to_text(source_order.shipping),
            "free_shipping_coupon": _code_text(source_order.free_shipping_coupon),
            "optimistic_shipping": None
            if source_order.optimistic_outcome is None
            else money_to_text(source_order.optimistic_outcome.shipping),
            "optimistic_free_shipping_coupon": None
            if source_order.optimistic_outcome is None
            else _code_text(source_order.optimistic_outcome.free_shipping_coupon),
            "shipping_basis": None if source_order.shipping_basis is None else source_order.shipping_basis.value,
        }
        for order_number, source_order in numbered_orders
    ]
    if order_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(source_orders), order_rows)


def _insert_items(connection: Connection, buy_plan_id: str, numbered_orders: list[tuple[int, SourceOrder]]) -> None:
    item_rows = [
        {
            "buy_plan_id": buy_plan_id,
            "order_number": order_number,
            "item_number": item_number,
            "line_number": item.line_number,
            "line_label": item.line_label,
            "product_id": item.product_id.value,
            "offer_id": item.offer_id.value,
            "payment_method": item.payment_method.value,
            "quantity": item.quantity.units,
            "unit_price": money_to_text(item.unit_price),
            "refs": list(item.refs),
            "expected_arrival": optional_date_to_text(item.expected_arrival),
            "arrival_is_estimated": item.arrival_is_estimated,
        }
        for order_number, source_order in numbered_orders
        for item_number, item in enumerate(source_order.items, start=1)
    ]
    if item_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(planned_items), item_rows)


def _insert_extras(connection: Connection, buy_plan_id: str, numbered_orders: list[tuple[int, SourceOrder]]) -> None:
    extra_rows = [
        {
            "buy_plan_id": buy_plan_id,
            "order_number": order_number,
            "extra_number": extra_number,
            "line_number": extra.line_number,
            "label": extra.label,
            "product_id": extra.product_id.value,
            "offer_id": extra.offer_id.value,
            "payment_method": extra.payment_method.value,
            "quantity": extra.quantity.units,
            "unit_price": money_to_text(extra.unit_price),
            "expected_arrival": optional_date_to_text(extra.expected_arrival),
            "arrival_is_estimated": extra.arrival_is_estimated,
        }
        for order_number, source_order in numbered_orders
        for extra_number, extra in enumerate(source_order.extras, start=1)
    ]
    if extra_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(order_extras), extra_rows)


def _insert_coupons(
    connection: Connection,
    coupon_table: Table,
    buy_plan_id: str,
    coupons_by_order_number: list[tuple[int, tuple[AppliedCoupon, ...]]],
) -> None:
    coupon_rows = [
        {
            "buy_plan_id": buy_plan_id,
            "order_number": order_number,
            "coupon_number": coupon_number,
            "code": coupon.code.value,
            "discount": money_to_text(coupon.discount),
        }
        for order_number, coupons in coupons_by_order_number
        for coupon_number, coupon in enumerate(coupons, start=1)
    ]
    if coupon_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(coupon_table), coupon_rows)


def _coupons_by_order_number(
    connection: Connection, coupon_table: Table, buy_plan_id: str
) -> defaultdict[int, list[AppliedCoupon]]:
    coupon_rows = connection.execute(
        select(coupon_table)
        .where(coupon_table.c.buy_plan_id == buy_plan_id)
        .order_by(coupon_table.c.order_number, coupon_table.c.coupon_number)
    )
    coupons_by_order_number: defaultdict[int, list[AppliedCoupon]] = defaultdict(list)
    for coupon_row in coupon_rows:
        coupons_by_order_number[coupon_row.order_number].append(
            AppliedCoupon(CouponCode(coupon_row.code), text_to_money(coupon_row.discount))
        )
    return coupons_by_order_number


def _insert_cashback(
    connection: Connection,
    cashback_table: Table,
    buy_plan_id: str,
    cashback_by_order_number: list[tuple[int, tuple[EarnedCashback, ...]]],
) -> None:
    cashback_rows = [
        {
            "buy_plan_id": buy_plan_id,
            "order_number": order_number,
            "cashback_number": cashback_number,
            "provider": earned.provider,
            "kind": earned.kind.value,
            "amount": money_to_text(earned.amount),
        }
        for order_number, earned_cashback in cashback_by_order_number
        for cashback_number, earned in enumerate(earned_cashback, start=1)
    ]
    if cashback_rows:  # SQLAlchemy rejects an executemany without parameters
        connection.execute(insert(cashback_table), cashback_rows)


def _cashback_by_order_number(
    connection: Connection, cashback_table: Table, buy_plan_id: str
) -> defaultdict[int, list[EarnedCashback]]:
    cashback_rows = connection.execute(
        select(cashback_table)
        .where(cashback_table.c.buy_plan_id == buy_plan_id)
        .order_by(cashback_table.c.order_number, cashback_table.c.cashback_number)
    )
    cashback_by_order_number: defaultdict[int, list[EarnedCashback]] = defaultdict(list)
    for cashback_row in cashback_rows:
        cashback_by_order_number[cashback_row.order_number].append(
            EarnedCashback(cashback_row.provider, CashbackKind(cashback_row.kind), text_to_money(cashback_row.amount))
        )
    return cashback_by_order_number


def _code_text(code: CouponCode | None) -> str | None:
    return None if code is None else code.value


def _code_of(text: str | None) -> CouponCode | None:
    return None if text is None else CouponCode(text)


def _planned_item_from(item_row: Row[Any]) -> PlannedItem:
    return PlannedItem(
        line_number=item_row.line_number,
        line_label=item_row.line_label,
        product_id=ProductId(item_row.product_id),
        offer_id=OfferId(item_row.offer_id),
        payment_method=PaymentMethod(item_row.payment_method),
        quantity=Quantity(item_row.quantity),
        unit_price=text_to_money(item_row.unit_price),
        refs=tuple(item_row.refs),
        expected_arrival=text_to_optional_date(item_row.expected_arrival),
        arrival_is_estimated=item_row.arrival_is_estimated,
    )


def _extra_item_from(extra_row: Row[Any]) -> ExtraItem:
    return ExtraItem(
        line_number=extra_row.line_number,
        label=extra_row.label,
        product_id=ProductId(extra_row.product_id),
        offer_id=OfferId(extra_row.offer_id),
        payment_method=PaymentMethod(extra_row.payment_method),
        quantity=Quantity(extra_row.quantity),
        unit_price=text_to_money(extra_row.unit_price),
        expected_arrival=text_to_optional_date(extra_row.expected_arrival),
        arrival_is_estimated=extra_row.arrival_is_estimated,
    )


def _unfulfillable_line_from(line_row: Row[Any]) -> UnfulfillableLine:
    return UnfulfillableLine(
        line_number=line_row.line_number,
        label=line_row.label,
        quantity=Quantity(line_row.quantity),
        reason=UnfulfillableReason(line_row.reason),
        refs=tuple(line_row.refs),
        available_units=line_row.available_units,
    )
