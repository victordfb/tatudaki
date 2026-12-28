import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal

from cava.core.shared_kernel.money import Money

PERCENT_STEP = Decimal("0.01")


@dataclass(frozen=True, slots=True, order=True)
class PurchaseId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> PurchaseId:
        return cls(uuid.uuid7())


@dataclass(frozen=True, slots=True)
class PurchasedItem:
    """What an order buys, as a snapshot of the plan: an offer, the plan's line (None: a useful extra) and units."""

    offer_id: str
    line_number: int | None
    quantity: int

    def __post_init__(self) -> None:
        if not self.offer_id.strip():
            raise ValueError("a purchased item needs an offer id")
        if self.quantity < 1:
            raise ValueError(f"a purchased item needs at least 1 unit, got {self.quantity}")


@dataclass(frozen=True, slots=True)
class Deviation:
    """What was paid minus what was planned; the percent is of the planned amount, half-up to two decimals, and None
    when nothing was planned (BR-BP-34)."""

    amount: Money
    percent: Decimal | None

    @classmethod
    def of(cls, planned: Money, paid: Money) -> Deviation:
        amount = paid - planned
        if planned.is_zero():
            return cls(amount, None)
        percent = (amount.amount / planned.amount * 100).quantize(PERCENT_STEP, rounding=ROUND_HALF_UP)
        return cls(amount, percent)


@dataclass(frozen=True, slots=True)
class AccuracyTargets:
    """The "about" figures of the validation: the plan total within 2% of the checkout, shipping within 10%."""

    total_percent: Decimal = Decimal("2.00")
    shipping_percent: Decimal = Decimal("10.00")


@dataclass(frozen=True, slots=True)
class Accuracy:
    planned: Money
    paid: Money
    deviation: Deviation
    planned_shipping: Money | None  # over the purchases that said what shipping they paid; None: none did
    shipping_paid: Money | None
    shipping_deviation: Deviation | None
    total_within_target: bool | None  # None: nothing recorded, or nothing was planned
    shipping_within_target: bool | None


DEFAULT_TARGETS = AccuracyTargets()


def accuracy_of(purchases: Iterable[Purchase], targets: AccuracyTargets = DEFAULT_TARGETS) -> Accuracy:
    recorded = tuple(purchases)
    planned = Money.total(purchase.planned_total for purchase in recorded)
    paid = Money.total(purchase.amount_paid for purchase in recorded)
    deviation = Deviation.of(planned, paid)
    with_shipping = [purchase for purchase in recorded if purchase.shipping_paid is not None]
    planned_shipping: Money | None = None
    shipping_paid: Money | None = None
    shipping_deviation: Deviation | None = None
    if with_shipping:
        planned_shipping = Money.total(purchase.planned_shipping for purchase in with_shipping)
        shipping_paid = Money.total(
            purchase.shipping_paid for purchase in with_shipping if purchase.shipping_paid is not None
        )
        shipping_deviation = Deviation.of(planned_shipping, shipping_paid)
    return Accuracy(
        planned,
        paid,
        deviation,
        planned_shipping,
        shipping_paid,
        shipping_deviation,
        _within(deviation, targets.total_percent) if recorded else None,
        None if shipping_deviation is None else _within(shipping_deviation, targets.shipping_percent),
    )


def _within(deviation: Deviation, target_percent: Decimal) -> bool | None:
    return None if deviation.percent is None else abs(deviation.percent) <= target_percent


@dataclass(frozen=True, slots=True)
class Purchase:
    """One source order that a person recorded as bought. It never changes, except that its arrival is added later
    (BR-BP-32, Q51 D8)."""

    purchase_id: PurchaseId
    shopping_list_id: uuid.UUID
    plan_id: uuid.UUID
    order_number: int
    source: str
    seller: str | None
    planned_total: Money
    planned_shipping: Money
    amount_paid: Money
    deviation: Deviation
    placed_at: datetime
    recorded_at: datetime
    recorded_by: str
    items: tuple[PurchasedItem, ...]
    coupon_codes: tuple[str, ...] = ()
    tracking: str | None = None
    shipping_paid: Money | None = None
    shipping_deviation: Deviation | None = None
    arrived_on: date | None = None
    arrival_business_days: int | None = None
    arrival_recorded_by: str | None = None
    arrival_recorded_at: datetime | None = None

    def __post_init__(self) -> None:
        if not self.amount_paid.is_positive():
            raise ValueError(f"a purchase needs an amount paid above zero, got {self.amount_paid}")
        if not self.recorded_by.strip():
            raise ValueError("a purchase needs to say who recorded it")
        if self.order_number < 1:
            raise ValueError(f"an order number starts at 1, got {self.order_number}")
        if not self.items:
            raise ValueError("a purchase needs its items")
        if self.shipping_paid is not None and (
            self.shipping_paid.is_negative() or self.shipping_paid > self.amount_paid
        ):
            raise ValueError(f"the shipping paid {self.shipping_paid} must be between zero and the amount paid")
        for name, instant in (("placed", self.placed_at), ("recorded", self.recorded_at)):
            if instant.tzinfo is None or instant.utcoffset() is None:
                raise ValueError(f"the purchase was {name} at a naive datetime {instant.isoformat()}")
        if (self.shipping_paid is None) != (self.shipping_deviation is None):
            raise ValueError("a purchase has a shipping deviation exactly when it has the shipping paid")

    @classmethod
    def record(
        cls,
        *,
        shopping_list_id: uuid.UUID,
        plan_id: uuid.UUID,
        order_number: int,
        source: str,
        seller: str | None,
        planned_total: Money,
        planned_shipping: Money,
        amount_paid: Money,
        placed_at: datetime,
        recorded_at: datetime,
        recorded_by: str,
        items: Sequence[PurchasedItem],
        coupon_codes: Sequence[str] = (),
        tracking: str | None = None,
        shipping_paid: Money | None = None,
    ) -> Purchase:
        return cls(
            purchase_id=PurchaseId.new(),
            shopping_list_id=shopping_list_id,
            plan_id=plan_id,
            order_number=order_number,
            source=source,
            seller=seller,
            planned_total=planned_total,
            planned_shipping=planned_shipping,
            amount_paid=amount_paid,
            deviation=Deviation.of(planned_total, amount_paid),
            placed_at=placed_at,
            recorded_at=recorded_at,
            recorded_by=recorded_by.strip(),
            items=tuple(items),
            coupon_codes=tuple(coupon_codes),
            tracking=tracking,
            shipping_paid=shipping_paid,
            shipping_deviation=None if shipping_paid is None else Deviation.of(planned_shipping, shipping_paid),
        )

    @property
    def is_arrived(self) -> bool:
        return self.arrived_on is not None

    def with_arrival(self, arrived_on: date, business_days: int, by: str, at: datetime) -> Purchase:
        if business_days < 0:
            raise ValueError(f"the business days of an arrival cannot be negative, got {business_days}")
        return replace(
            self,
            arrived_on=arrived_on,
            arrival_business_days=business_days,
            arrival_recorded_by=by.strip(),
            arrival_recorded_at=at,
        )
