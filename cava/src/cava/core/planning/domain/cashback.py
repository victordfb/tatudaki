from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from cava.core.planning.domain.coupon import Coupon
from cava.core.planning.domain.values import OrderGroup
from cava.core.shared_kernel.money import Money


class CashbackKind(StrEnum):
    """A portal (a cashback site such as Méliuz) or the source's own program; one portal per order, and the source's
    own program stacks with it (BR-DSC-12)."""

    PORTAL = "portal"
    SOURCE_PROGRAM = "source_program"


@dataclass(frozen=True, slots=True)
class CashbackRule:
    """Cashback terms as planning sees them: one provider's rate at one source, earned per placed order of any of that
    source's order groups (BR-DSC-11); identified inside a problem by (source, provider)."""

    source: str
    provider: str
    kind: CashbackKind
    percent: Decimal
    cap: Money | None = None  # None: uncapped
    minimum: Money | None = None  # None: no minimum order
    valid_until: datetime | None = None  # None: no known end
    void_with_outside_coupons: bool = False  # True: a coupon not from this provider voids it (BR-DSC-12)
    provider_enabled: bool = True  # False: the provider is switched off and earns nothing (BR-DSC-11)

    def __post_init__(self) -> None:
        if not self.source.strip():
            raise ValueError("a cashback rule needs a source")
        if not self.provider.strip():
            raise ValueError("a cashback rule needs a provider")
        if type(self.percent) is not Decimal:
            raise TypeError(
                f"the cashback of {self.provider} at {self.source} needs a Decimal percent, "
                f"got {type(self.percent).__name__}"
            )
        if not Decimal(0) < self.percent < Decimal(100):
            raise ValueError(
                f"the cashback of {self.provider} at {self.source} must be between 0 and 100 percent, "
                f"got {self.percent}"
            )
        if self.cap is not None and not self.cap.is_positive():
            raise ValueError(f"the cashback cap of {self.provider} at {self.source} must be positive, got {self.cap}")
        if self.minimum is not None and not self.minimum.is_positive():
            raise ValueError(
                f"the cashback minimum of {self.provider} at {self.source} must be positive, got {self.minimum}"
            )
        if self.valid_until is not None and (self.valid_until.tzinfo is None or self.valid_until.utcoffset() is None):
            raise ValueError(
                f"the cashback of {self.provider} at {self.source} ends at a naive datetime "
                f"{self.valid_until.isoformat()}"
            )

    @property
    def key(self) -> tuple[str, str]:
        return (self.source, self.provider)

    def is_expired_at(self, instant: datetime) -> bool:
        """Validity is inclusive: a rule valid until 23:59 still pays at 23:59."""
        return self.valid_until is not None and instant > self.valid_until

    def applies_to(self, order_group: OrderGroup) -> bool:
        return order_group.source == self.source

    def is_voided_by(self, used_coupons: Iterable[Coupon]) -> bool:
        return self.void_with_outside_coupons and any(
            coupon.cashback_provider != self.provider for coupon in used_coupons
        )

    def cashback_for(self, items_subtotal: Money, coupon_discount: Money) -> Money:
        """Zero below the minimum, which is met by the items subtotal at the prices paid, before coupons; otherwise
        rate x (items subtotal - coupon discounts), shipping excluded, half-up to the centavo, then capped (BR-DSC-11,
        B8)."""
        if self.minimum is not None and items_subtotal < self.minimum:
            return Money.zero()
        cashback = Money.rounded_half_up((items_subtotal - coupon_discount).scaled_by(self.percent) / Decimal(100))
        return cashback if self.cap is None else min(cashback, self.cap)


@dataclass(frozen=True, slots=True)
class EarnedCashback:
    """What one provider pays back later on one order; never part of pay now (BR-BP-15)."""

    provider: str
    kind: CashbackKind
    amount: Money

    def __post_init__(self) -> None:
        if not self.provider.strip():
            raise ValueError("an earned cashback needs a provider")
        if not self.amount.is_positive():
            raise ValueError(f"the cashback of {self.provider} needs a positive amount, got {self.amount}")


def earned_cashback(
    rules: Iterable[CashbackRule],
    items_subtotal: Money,
    coupon_discount: Money,
    used_coupons: Sequence[Coupon],
) -> tuple[EarnedCashback, ...]:
    """The cashback one order earns: every rule that is not voided and gives a positive amount; of the portals, only
    the best one (ties: the provider name first in order); the source's own program stacks (BR-DSC-11, BR-DSC-12).
    Sorted by kind then provider."""
    paying = [
        (rule, amount)
        for rule in rules
        if not rule.is_voided_by(used_coupons)
        and (amount := rule.cashback_for(items_subtotal, coupon_discount)).is_positive()
    ]
    portals = sorted(
        ((rule, amount) for rule, amount in paying if rule.kind is CashbackKind.PORTAL),
        key=lambda paying_rule: (-paying_rule[1].amount, paying_rule[0].provider),
    )
    source_programs = [(rule, amount) for rule, amount in paying if rule.kind is CashbackKind.SOURCE_PROGRAM]
    return tuple(
        sorted(
            (EarnedCashback(rule.provider, rule.kind, amount) for rule, amount in portals[:1] + source_programs),
            key=lambda earned: (earned.kind.value, earned.provider),
        )
    )
