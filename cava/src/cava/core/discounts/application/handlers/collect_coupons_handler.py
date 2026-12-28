from datetime import datetime, time
from decimal import Decimal
from typing import Never

from cava.core.discounts.application.commands.collect_coupons import (
    CollectCoupons,
    CouponCollectionReport,
    CouponsCollected,
)
from cava.core.discounts.application.ports.coupon_provider import (
    CouponProviderFailure,
    CouponProviderInfo,
    CouponProviders,
    CouponsRead,
    ScrapedAmount,
    ScrapedCoupon,
    ScrapedFreeShipping,
    ScrapedPercent,
)
from cava.core.discounts.application.ports.coupon_repository import CouponRepository
from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    Coupon,
    CouponCode,
    CouponDiscount,
    CouponMinimum,
    CouponProvenance,
    FreeShippingDiscount,
    MinimumBase,
    PercentDiscount,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, Clock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result

_UNKNOWN_PROVIDER = "unknown_provider"
_UNEXPECTED = "unexpected"


class _Counts:
    def __init__(self, unreadable: int = 0) -> None:
        self.added = 0
        self.seen_again = 0
        self.terms_changed = 0
        self.unreadable = unreadable
        self.expired_skipped = 0


class CollectCouponsHandler:
    def __init__(self, providers: CouponProviders, coupons: CouponRepository, clock: Clock) -> None:
        self._providers = providers
        self._coupons = coupons
        self._clock = clock

    def handle(self, request: CollectCoupons) -> Result[CouponsCollected, Never]:
        registered = {info.provider_id: info for info in self._providers.providers()}
        wanted = tuple(registered) if request.provider_ids is None else tuple(dict.fromkeys(request.provider_ids))
        reports = tuple(self._collect(provider_id, registered.get(provider_id)) for provider_id in wanted)
        return Ok(CouponsCollected(reports))

    def _collect(self, provider_id: str, info: CouponProviderInfo | None) -> CouponCollectionReport:
        if info is None:
            return _failed(provider_id, "", CouponProviderFailure(_UNKNOWN_PROVIDER, f"no provider {provider_id!r}"))
        try:
            with self._providers.open(provider_id) as provider:
                fetched = provider.fetch()
        except Exception as error:  # one provider must never stop the others
            return _failed(provider_id, info.source, CouponProviderFailure(_UNEXPECTED, type(error).__name__))
        if isinstance(fetched, Err):
            return _failed(provider_id, info.source, fetched.error)
        try:
            counts = self._store(info, fetched.value)
        except Exception as error:
            return _failed(provider_id, info.source, CouponProviderFailure(_UNEXPECTED, type(error).__name__))
        return CouponCollectionReport(
            provider_id,
            info.source,
            counts.added,
            counts.seen_again,
            counts.terms_changed,
            counts.unreadable,
            counts.expired_skipped,
            None,
            None,
        )

    def _store(self, info: CouponProviderInfo, read: CouponsRead) -> _Counts:
        now = self._clock.now()
        counts = _Counts(read.unreadable)
        seen_keys: set[tuple[str | None, str]] = set()
        for scraped in read.coupons:
            try:
                code = CouponCode(scraped.code)
                discount = _discount_of(scraped)
                minimum = _minimum_of(scraped)
            except ValueError, TypeError, ArithmeticError:
                counts.unreadable += 1
                continue
            key = (scraped.seller, code.value)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            current = self._coupons.find_current(info.source, scraped.seller, code, now)
            if current is not None:
                if current.discount != discount or current.minimum != minimum:
                    counts.terms_changed += 1
                self._coupons.record_sighting(current.coupon_id, now)
                counts.seen_again += 1
                continue
            expires_at = _end_of_day(scraped)
            if expires_at is not None and now > expires_at:
                counts.expired_skipped += 1
                continue
            try:
                coupon, event = Coupon.add(
                    source=info.source,
                    code=code,
                    discount=discount,
                    now=now,
                    by=f"scraper:{info.provider_id}",
                    provenance=CouponProvenance.SCRAPED,
                    seller=scraped.seller,
                    minimum=minimum,
                    eligibility_known=not scraped.scoped,
                    expires_at=expires_at,
                    origin=info.provider_id,
                    seen_at=now,
                )
            except ValueError, TypeError, ArithmeticError:
                counts.unreadable += 1
                continue
            self._coupons.add(coupon, event)
            counts.added += 1
        return counts


def _failed(provider_id: str, source: str, failure: CouponProviderFailure) -> CouponCollectionReport:
    return CouponCollectionReport(provider_id, source, 0, 0, 0, 0, 0, failure.kind, failure.detail)


def _discount_of(scraped: ScrapedCoupon) -> CouponDiscount:
    match scraped.discount:
        case ScrapedPercent(percent=percent, cap=cap):
            return PercentDiscount(_decimal(percent), None if cap is None else Money.of(_decimal(cap)))
        case ScrapedAmount(amount=amount):
            return AmountDiscount(Money.of(_decimal(amount)))
        case ScrapedFreeShipping():
            return FreeShippingDiscount()


def _minimum_of(scraped: ScrapedCoupon) -> CouponMinimum | None:
    if scraped.minimum_amount is None:
        return None
    return CouponMinimum(Money.of(_decimal(scraped.minimum_amount)), MinimumBase.ELIGIBLE_ITEMS)


def _end_of_day(scraped: ScrapedCoupon) -> datetime | None:
    if scraped.expires_on is None:
        return None
    return datetime.combine(scraped.expires_on, time.max, BUSINESS_TIME_ZONE)


def _decimal(value: Decimal) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(value)
