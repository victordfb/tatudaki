from dataclasses import dataclass
from typing import Never

from cava.core.shared_kernel.messaging import Command

# Entry modules may import this module, so it carries primitives only, never discounts-domain types.


@dataclass(frozen=True, slots=True)
class CouponCollectionReport:
    provider_id: str
    source: str
    added: int
    seen_again: int
    terms_changed: int  # stored coupons whose terms differ from the page; their terms are kept
    unreadable: int
    expired_skipped: int
    failure_kind: str | None  # None: the provider was read
    failure_detail: str | None


@dataclass(frozen=True, slots=True)
class CouponsCollected:
    reports: tuple[CouponCollectionReport, ...]  # one per provider, failed ones included


@dataclass(frozen=True, slots=True)
class CollectCoupons(Command[CouponsCollected, Never]):
    """Reads each coupon provider and stores what it finds as unverified coupons, or records a new sighting.

    `provider_ids` selects providers; None means every registered one. An unknown id is reported as a failure.
    """

    provider_ids: tuple[str, ...] | None = None
