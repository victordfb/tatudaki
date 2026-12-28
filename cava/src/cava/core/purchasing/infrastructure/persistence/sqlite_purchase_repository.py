import json
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Connection, Engine, Row, insert, select

from cava.core.purchasing.application.ports.shipping_actuals import RecordedShipping
from cava.core.purchasing.domain.purchase import Deviation, Purchase, PurchasedItem, PurchaseId
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.purchasing.infrastructure.persistence.tables import purchase_items, purchase_lists, purchases
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    money_to_text,
    optional_instant_to_text,
    optional_money_to_text,
    text_to_instant,
    text_to_money,
    text_to_optional_date,
    text_to_optional_instant,
    text_to_optional_money,
)


class SqlitePurchaseRepository:
    """Also the `ShippingActuals` of the estimate table: what its purchases paid for shipping and waited."""

    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add_with_freeze(self, purchase: Purchase, frozen_list: PurchaseList) -> None:
        with self._engine.begin() as connection:
            connection.execute(insert(purchases).values(_row_of(purchase)))
            for item_number, item in enumerate(purchase.items, start=1):
                connection.execute(
                    insert(purchase_items).values(
                        purchase_id=str(purchase.purchase_id.value),
                        item_number=item_number,
                        offer_id=item.offer_id,
                        line_number=item.line_number,
                        quantity=item.quantity,
                    )
                )
            frozen_at = optional_instant_to_text(frozen_list.frozen_at)
            connection.execute(
                purchase_lists.update()
                .where(
                    purchase_lists.c.shopping_list_id == str(frozen_list.shopping_list_id),
                    purchase_lists.c.frozen_at.is_(None),
                )
                .values(frozen_at=frozen_at)
            )

    def get(self, purchase_id: PurchaseId) -> Purchase | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(purchases).where(purchases.c.id == str(purchase_id.value))).one_or_none()
            return None if row is None else _load([row], connection)[0]

    def for_list(self, shopping_list_id: uuid.UUID) -> tuple[Purchase, ...]:
        return self._select(purchases.c.shopping_list_id == str(shopping_list_id))

    def for_plan_order(self, plan_id: uuid.UUID, order_number: int) -> Purchase | None:
        found = self._select(purchases.c.plan_id == str(plan_id), purchases.c.order_number == order_number)
        return found[0] if found else None

    def placed_between(self, since: datetime, until: datetime) -> tuple[Purchase, ...]:
        return self._select(
            purchases.c.placed_at >= instant_to_text(since), purchases.c.placed_at <= instant_to_text(until)
        )

    def set_arrival(self, purchase_id: PurchaseId, arrived_on: date, business_days: int, by: str, at: datetime) -> None:
        with self._engine.begin() as connection:
            updated = connection.execute(
                purchases.update()
                .where(purchases.c.id == str(purchase_id.value))
                .values(
                    arrived_on=arrived_on.isoformat(),
                    arrival_business_days=business_days,
                    arrival_recorded_by=by.strip(),
                    arrival_recorded_at=instant_to_text(at),
                )
            )
            if updated.rowcount != 1:
                raise ValueError(f"purchase {purchase_id.value} was never recorded")

    def recent(self, source: str, limit: int) -> tuple[RecordedShipping, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(purchases.c.shipping_paid, purchases.c.arrival_business_days)
                .where(purchases.c.source == source)
                .order_by(purchases.c.placed_at.desc(), purchases.c.id.desc())
                .limit(limit)
            )
            return tuple(
                RecordedShipping(text_to_optional_money(row.shipping_paid), row.arrival_business_days) for row in rows
            )

    def _select(self, *conditions: Any) -> tuple[Purchase, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(purchases).where(*conditions).order_by(purchases.c.recorded_at, purchases.c.id)
            ).all()
            return tuple(_load(rows, connection))


def _row_of(purchase: Purchase) -> dict[str, Any]:
    shipping = purchase.shipping_deviation
    return {
        "id": str(purchase.purchase_id.value),
        "shopping_list_id": str(purchase.shopping_list_id),
        "plan_id": str(purchase.plan_id),
        "order_number": purchase.order_number,
        "source": purchase.source,
        "seller": purchase.seller,
        "planned_total": money_to_text(purchase.planned_total),
        "planned_shipping": money_to_text(purchase.planned_shipping),
        "amount_paid": money_to_text(purchase.amount_paid),
        "deviation_amount": money_to_text(purchase.deviation.amount),
        "deviation_percent": _percent_to_text(purchase.deviation.percent),
        "placed_at": instant_to_text(purchase.placed_at),
        "recorded_at": instant_to_text(purchase.recorded_at),
        "recorded_by": purchase.recorded_by,
        "coupon_codes": json.dumps(list(purchase.coupon_codes)),
        "tracking": purchase.tracking,
        "shipping_paid": optional_money_to_text(purchase.shipping_paid),
        "shipping_deviation_amount": None if shipping is None else money_to_text(shipping.amount),
        "shipping_deviation_percent": None if shipping is None else _percent_to_text(shipping.percent),
        "arrived_on": None if purchase.arrived_on is None else purchase.arrived_on.isoformat(),
        "arrival_business_days": purchase.arrival_business_days,
        "arrival_recorded_by": purchase.arrival_recorded_by,
        "arrival_recorded_at": optional_instant_to_text(purchase.arrival_recorded_at),
    }


def _percent_to_text(percent: Decimal | None) -> str | None:
    return None if percent is None else str(percent)


def _text_to_percent(text: str | None) -> Decimal | None:
    return None if text is None else Decimal(text)


def _load(rows: Sequence[Row[Any]], connection: Connection) -> list[Purchase]:
    items_by_purchase: defaultdict[str, list[PurchasedItem]] = defaultdict(list)
    item_rows = connection.execute(
        select(purchase_items)
        .where(purchase_items.c.purchase_id.in_([row.id for row in rows]))
        .order_by(purchase_items.c.purchase_id, purchase_items.c.item_number)
    )
    for item_row in item_rows:
        items_by_purchase[item_row.purchase_id].append(
            PurchasedItem(item_row.offer_id, item_row.line_number, item_row.quantity)
        )
    return [_purchase_from(row, tuple(items_by_purchase[row.id])) for row in rows]


def _purchase_from(row: Row[Any], items: tuple[PurchasedItem, ...]) -> Purchase:
    shipping_deviation = None
    if row.shipping_paid is not None:
        shipping_deviation = Deviation(
            text_to_money(row.shipping_deviation_amount), _text_to_percent(row.shipping_deviation_percent)
        )
    paid: Money = text_to_money(row.amount_paid)
    return Purchase(
        purchase_id=PurchaseId(uuid.UUID(row.id)),
        shopping_list_id=uuid.UUID(row.shopping_list_id),
        plan_id=uuid.UUID(row.plan_id),
        order_number=row.order_number,
        source=row.source,
        seller=row.seller,
        planned_total=text_to_money(row.planned_total),
        planned_shipping=text_to_money(row.planned_shipping),
        amount_paid=paid,
        deviation=Deviation(text_to_money(row.deviation_amount), _text_to_percent(row.deviation_percent)),
        placed_at=text_to_instant(row.placed_at),
        recorded_at=text_to_instant(row.recorded_at),
        recorded_by=row.recorded_by,
        items=items,
        coupon_codes=tuple(json.loads(row.coupon_codes)),
        tracking=row.tracking,
        shipping_paid=text_to_optional_money(row.shipping_paid),
        shipping_deviation=shipping_deviation,
        arrived_on=text_to_optional_date(row.arrived_on),
        arrival_business_days=row.arrival_business_days,
        arrival_recorded_by=row.arrival_recorded_by,
        arrival_recorded_at=text_to_optional_instant(row.arrival_recorded_at),
    )
