from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, Engine, Row, insert, select

from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    Coupon,
    CouponCode,
    CouponDiscount,
    CouponId,
    CouponMinimum,
    CouponProvenance,
    CouponVerificationState,
    FreeShippingDiscount,
    MinimumBase,
    PercentDiscount,
)
from cava.core.discounts.domain.coupon_event import CouponEvent, CouponEventKind
from cava.core.discounts.infrastructure.persistence.tables import coupon_eligible_products, coupon_events, coupons
from cava.core.shared_kernel.stored_values import (
    instant_to_text,
    money_to_text,
    optional_instant_to_text,
    optional_money_to_text,
    text_to_instant,
    text_to_money,
    text_to_optional_instant,
    text_to_optional_money,
)


class SqliteCouponRepository:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def add(self, coupon: Coupon, event: CouponEvent) -> None:
        with self._engine.begin() as connection:
            connection.execute(insert(coupons).values(_row_of(coupon)))
            _insert_eligible_products(connection, coupon)
            _insert_event(connection, event)

    def get(self, coupon_id: CouponId) -> Coupon | None:
        with self._engine.connect() as connection:
            row = connection.execute(select(coupons).where(coupons.c.id == str(coupon_id.value))).first()
            return None if row is None else _coupon_from(row, _products_of(connection, [row.id]))

    def find_current(self, source: str, seller: str | None, code: CouponCode, at: datetime) -> Coupon | None:
        seller_matches = coupons.c.seller.is_(None) if seller is None else coupons.c.seller == seller
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(coupons).where(coupons.c.source == source, seller_matches, coupons.c.code == code.value)
            ).all()
            products = _products_of(connection, [row.id for row in rows])
            found = (_coupon_from(row, products) for row in rows)
            return next((coupon for coupon in found if not coupon.is_expired_at(at)), None)

    def save(self, coupon: Coupon, event: CouponEvent) -> None:
        row = _row_of(coupon)
        with self._engine.begin() as connection:
            updated = connection.execute(coupons.update().where(coupons.c.id == row["id"]).values(row))
            if updated.rowcount != 1:
                raise ValueError(f"coupon {row['id']} was never added")
            _insert_event(connection, event)

    def record_sighting(self, coupon_id: CouponId, at: datetime) -> None:
        with self._engine.begin() as connection:
            row = connection.execute(select(coupons).where(coupons.c.id == str(coupon_id.value))).first()
            if row is None:
                raise ValueError(f"coupon {coupon_id.value} was never added")
            seen = _coupon_from(row, {}).seen_again(at)
            connection.execute(
                coupons.update()
                .where(coupons.c.id == row.id)
                .values(
                    first_seen_at=optional_instant_to_text(seen.first_seen_at),
                    last_seen_at=optional_instant_to_text(seen.last_seen_at),
                )
            )

    def list_all(self) -> tuple[Coupon, ...]:
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(coupons).order_by(coupons.c.source, coupons.c.seller, coupons.c.code, coupons.c.added_at)
            ).all()
            products = _products_of(connection, [row.id for row in rows])
            return tuple(_coupon_from(row, products) for row in rows)

    def events_of(self, coupon_ids: Iterable[CouponId]) -> dict[CouponId, tuple[CouponEvent, ...]]:
        ids = [coupon_id for coupon_id in coupon_ids]
        events: dict[CouponId, list[CouponEvent]] = {coupon_id: [] for coupon_id in ids}
        with self._engine.connect() as connection:
            rows = connection.execute(
                select(coupon_events)
                .where(coupon_events.c.coupon_id.in_([str(coupon_id.value) for coupon_id in ids]))
                .order_by(coupon_events.c.at, coupon_events.c.id)
            )
            for row in rows:
                events[CouponId(UUID(row.coupon_id))].append(
                    CouponEvent(
                        UUID(row.coupon_id),
                        CouponEventKind(row.kind),
                        text_to_instant(row.at),
                        row.recorded_by,
                        row.note,
                    )
                )
        return {coupon_id: tuple(own) for coupon_id, own in events.items()}


def _insert_event(connection: Connection, event: CouponEvent) -> None:
    connection.execute(
        insert(coupon_events).values(
            coupon_id=str(event.coupon_id),
            kind=event.kind.value,
            at=instant_to_text(event.at),
            recorded_by=event.by,
            note=event.note,
        )
    )


def _insert_eligible_products(connection: Connection, coupon: Coupon) -> None:
    if coupon.eligible_product_ids:
        connection.execute(
            insert(coupon_eligible_products),
            [
                {"coupon_id": str(coupon.coupon_id.value), "product_id": product_id}
                for product_id in sorted(coupon.eligible_product_ids)
            ],
        )


def _row_of(coupon: Coupon) -> dict[str, Any]:
    percent = cap = amount = None
    match coupon.discount:
        case PercentDiscount(percent=percent_value, cap=cap_value):
            kind = "percent"
            percent = str(percent_value)
            cap = optional_money_to_text(cap_value)
        case AmountDiscount(amount=amount_value):
            kind = "amount"
            amount = money_to_text(amount_value)
        case FreeShippingDiscount():
            kind = "free_shipping"
    minimum = coupon.minimum
    return {
        "id": str(coupon.coupon_id.value),
        "source": coupon.source,
        "seller": coupon.seller,
        "code": coupon.code.value,
        "provenance": coupon.provenance.value,
        "discount_kind": kind,
        "percent": percent,
        "cap": cap,
        "amount": amount,
        "minimum_amount": None if minimum is None else money_to_text(minimum.amount),
        "minimum_base": None if minimum is None else minimum.base.value,
        "stackable": coupon.stackable,
        "multi_use": coupon.multi_use,
        "expires_at": optional_instant_to_text(coupon.expires_at),
        "eligibility_known": coupon.eligibility_known,
        "cashback_provider": coupon.cashback_provider,
        "verification": coupon.verification.value,
        "verified_at": optional_instant_to_text(coupon.verified_at),
        "added_at": instant_to_text(coupon.added_at),
        "origin": coupon.origin,
        "first_seen_at": optional_instant_to_text(coupon.first_seen_at),
        "last_seen_at": optional_instant_to_text(coupon.last_seen_at),
    }


def _products_of(connection: Connection, coupon_ids: list[str]) -> dict[str, frozenset[str]]:
    if not coupon_ids:
        return {}
    products: dict[str, set[str]] = {}
    rows = connection.execute(
        select(coupon_eligible_products).where(coupon_eligible_products.c.coupon_id.in_(coupon_ids))
    )
    for row in rows:
        products.setdefault(row.coupon_id, set()).add(row.product_id)
    return {coupon_id: frozenset(product_ids) for coupon_id, product_ids in products.items()}


def _coupon_from(row: Row[Any], products: dict[str, frozenset[str]]) -> Coupon:
    discount: CouponDiscount
    match row.discount_kind:
        case "percent":
            discount = PercentDiscount(Decimal(row.percent), text_to_optional_money(row.cap))
        case "amount":
            discount = AmountDiscount(text_to_money(row.amount))
        case _:
            discount = FreeShippingDiscount()
    minimum = None
    if row.minimum_amount is not None:
        minimum = CouponMinimum(text_to_money(row.minimum_amount), MinimumBase(row.minimum_base))
    return Coupon(
        coupon_id=CouponId(UUID(row.id)),
        source=row.source,
        code=CouponCode(row.code),
        discount=discount,
        added_at=text_to_instant(row.added_at),
        seller=row.seller,
        minimum=minimum,
        eligible_product_ids=products.get(row.id),
        eligibility_known=row.eligibility_known,
        stackable=row.stackable,
        multi_use=row.multi_use,
        expires_at=text_to_optional_instant(row.expires_at),
        cashback_provider=row.cashback_provider,
        provenance=CouponProvenance(row.provenance),
        verification=CouponVerificationState(row.verification),
        verified_at=text_to_optional_instant(row.verified_at),
        origin=row.origin,
        first_seen_at=text_to_optional_instant(row.first_seen_at),
        last_seen_at=text_to_optional_instant(row.last_seen_at),
    )
