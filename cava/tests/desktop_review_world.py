from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from cava.core.collection.application.commands.collect_offers import OffersCollected, SourceRunOutcome
from cava.core.collection.application.queries.list_sources_health import SourceHealthView
from cava.core.discounts.application.queries.list_cashback_rules import CashbackRuleView
from cava.core.discounts.application.queries.list_coupons import CouponView
from cava.core.identification.application.queries.list_review_items import ReviewCandidateView, ReviewItemView
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from cava.desktop.browser_launcher import BrowserOpenFailed

OPENED = datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)
CHECKED = datetime(2026, 12, 28, 12, 0, tzinfo=BUSINESS_TIME_ZONE)
P1 = UUID("00000000-0000-0000-0000-0000000000c1")
P2 = UUID("00000000-0000-0000-0000-0000000000c2")
ITEM_1 = UUID("00000000-0000-0000-0000-0000000000d1")
ITEM_2 = UUID("00000000-0000-0000-0000-0000000000d2")
SN770 = "WD Black SN770 1TB"


class ManualDispatcher:
    """Holds every job until the test finishes it, so results can arrive late or out of order."""

    def __init__(self) -> None:
        self.pending: list[tuple[Callable[[], Any], Callable[[Any], None]]] = []

    def run_in_background[T](self, work: Callable[[], T], on_done: Callable[[T], None]) -> None:
        self.pending.append((work, on_done))

    def finish(self, index: int = 0) -> None:
        work, on_done = self.pending.pop(index)
        on_done(work())

    def finish_all(self) -> None:
        while self.pending:
            self.finish(0)


class FakeLauncher:
    """A `BrowserLauncher` that records calls; `open_now` says whether its browser is still open."""

    def __init__(self, result: Result[None, BrowserOpenFailed] | None = None, open_now: bool = False) -> None:
        self.opened: list[str] = []
        self.result: Result[None, BrowserOpenFailed] = Ok(None) if result is None else result
        self.open_now = open_now

    def open(self, source_id: str) -> Result[None, BrowserOpenFailed]:
        self.opened.append(source_id)
        return self.result

    def is_open(self, source_id: str) -> bool:
        return self.open_now


def a_candidate(
    name: str = SN770,
    reason: str = "EAN",
    similarity: int | None = None,
    product_id: UUID = P1,
) -> ReviewCandidateView:
    return ReviewCandidateView(product_id, name, reason, similarity)  # type: ignore[arg-type]


def a_review_item(
    title: str = "MLB123",
    item_id: UUID = ITEM_1,
    source: str = "mercado-livre",
    candidates: tuple[ReviewCandidateView, ...] | None = None,
    opened_at: datetime = OPENED,
    gtin: str | None = None,
    brand: str | None = None,
    model: str | None = None,
    mpn: str | None = None,
    url: str = "https://example.test/MLB123",
) -> ReviewItemView:
    return ReviewItemView(
        item_id=item_id,
        opened_at=opened_at,
        listing_id=uuid4(),
        source=source,
        title=title,
        url=url,
        gtin=gtin,
        brand=brand,
        model=model,
        mpn=mpn,
        candidates=(a_candidate(),) if candidates is None else candidates,
    )


def a_source(
    source: str = "kabum",
    name: str = "Kabum",
    health: str | None = "healthy",
    reason: str | None = None,
    detail: str | None = None,
    stale: bool = False,
    since: datetime | None = CHECKED,
    checked_at: datetime | None = CHECKED,
    results: int | None = 42,
    last_healthy_at: datetime | None = None,
) -> SourceHealthView:
    return SourceHealthView(
        source=source,
        name=name,
        health=health,
        reason=reason,
        detail=detail,
        offers_are_stale=stale,
        since=since,
        checked_at=checked_at,
        last_run_results=results,
        last_healthy_at=last_healthy_at,
        last_healthy_results=None,
    )


def a_blocked_source(
    source: str = "mercado-livre", name: str = "Mercado Livre", stale: bool = True
) -> SourceHealthView:
    return a_source(source, name, "blocked", "human_check", "HumanCheck while searching", stale)


def a_source_run(
    source: str = "kabum",
    status: str = "completed",
    snapshots: int = 42,
    failed_reads: int = 0,
    failure_kind: str | None = None,
    health: str | None = "healthy",
) -> SourceRunOutcome:
    return SourceRunOutcome(
        run_id=uuid4(),
        source=source,
        status=status,  # type: ignore[arg-type]
        snapshots=snapshots,
        suspect_snapshots=0,
        closed_listings=0,
        failed_reads=failed_reads,
        failure_kind=failure_kind,
        failure_detail=None,
        health=health,
    )


def collected(*runs: SourceRunOutcome) -> OffersCollected:
    return OffersCollected(runs)


def a_monitoring_run(status: str = "completed") -> MonitoringRunView:
    return MonitoringRunView(
        run_id=uuid4(),
        status=status,
        trigger="scheduled",
        due_at=CHECKED,
        started_at=CHECKED,
        finished_at=None,
        skip_reason=None,
        failure_kind=None,
        failure_detail=None,
        sources=(),
        lists=(),
    )


def a_coupon(
    code: str = "VERAO10",
    coupon_id: UUID | None = None,
    source: str = "Kabum",
    kind: str = "percent",
    percent: str | None = "10",
    cap: str | None = "50.00",
    amount: str | None = None,
    seller: str | None = None,
    expires_at: datetime | None = None,
    is_expired: bool = False,
    verification: str = "unverified",
    verified_until: datetime | None = None,
    provenance: str = "manual",
    origin: str | None = None,
) -> CouponView:
    return CouponView(
        coupon_id=uuid4() if coupon_id is None else coupon_id,
        source=source,
        seller=seller,
        code=code,
        provenance=provenance,  # type: ignore[arg-type]
        discount_kind=kind,  # type: ignore[arg-type]
        percent=None if percent is None else Decimal(percent),
        cap=None if cap is None else Decimal(cap),
        amount=None if amount is None else Decimal(amount),
        minimum_amount=None,
        minimum_base=None,
        eligible_product_ids=None,
        eligibility_known=True,
        stackable=None,
        multi_use=False,
        expires_at=expires_at,
        is_expired=is_expired,
        cashback_provider=None,
        verification=verification,  # type: ignore[arg-type]
        verified_at=None,
        verified_until=verified_until,
        added_at=CHECKED,
        origin=origin,
        first_seen_at=None,
        last_seen_at=None,
        history=(),
    )


def a_rule(
    source: str = "Kabum",
    provider: str = "Méliuz",
    kind: str = "portal",
    percent: str = "3.5",
    cap: str | None = "40.00",
    minimum: str | None = "100.00",
    valid_until: date | None = date(2027, 1, 31),
    void: bool = False,
    origin: str = "manual",
    version: int = 1,
    enabled: bool = True,
) -> CashbackRuleView:
    return CashbackRuleView(
        rule_id=uuid4(),
        source=source,
        provider=provider,
        kind=kind,  # type: ignore[arg-type]
        percent=Decimal(percent),
        cap=None if cap is None else Money.of(cap),
        minimum=None if minimum is None else Money.of(minimum),
        valid_until=valid_until,
        void_with_outside_coupons=void,
        origin=origin,  # type: ignore[arg-type]
        version=version,
        created_at=datetime(2026, 12, 1, tzinfo=UTC),
        ended_at=None,
        provider_enabled=enabled,
    )


def failed(error: object) -> Err[Any]:
    return Err(error)
