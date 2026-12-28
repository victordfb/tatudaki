from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import build_coupon_providers, build_mediator, build_stored_coupon_catalog
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.discounts.application.commands.add_coupon import AddCoupon, CouponAlreadyExists
from cava.core.discounts.application.commands.collect_coupons import CollectCoupons, CouponsCollected
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import CouponExpired, CouponNotFound, VerifyCoupon
from cava.core.discounts.application.ports.coupon_provider import (
    CouponProvider,
    CouponProviderFailure,
    CouponProviderInfo,
    CouponsRead,
    ScrapedCoupon,
    ScrapedPercent,
)
from cava.core.discounts.application.queries.list_coupons import ListCoupons
from cava.core.planning.domain.coupon import CouponPriceBase, CouponPriceBaseRule, CouponVerification
from cava.core.planning.domain.values import OrderGroup
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


@pytest.fixture
def mediator(engine: Engine, clock: FakeClock) -> Mediator:
    return build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), (), (), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
    )


def test_add_verify_and_list_run_through_the_mediator_on_a_real_sqlite_file(
    mediator: Mediator, clock: FakeClock
) -> None:
    added = mediator.send(AddCoupon(source="Kabum", code="tatu10", percent=Decimal(10), recorded_by="victor"))
    assert isinstance(added, Ok)
    coupon_id = added.value

    clock.set(NOW + timedelta(hours=1))
    verified = mediator.send(VerifyCoupon(coupon_id, "ana"))
    assert isinstance(verified, Ok)
    assert verified.value.verified_at == NOW + timedelta(hours=1)
    assert verified.value.verified_until == NOW + timedelta(hours=1, days=7)

    listed = mediator.send(ListCoupons())
    assert isinstance(listed, Ok)
    [view] = listed.value
    assert view.coupon_id == coupon_id
    assert view.code == "TATU10"
    assert view.verification == "verified"
    assert [(event.kind, event.by) for event in view.history] == [("added", "victor"), ("verified", "ana")]


def test_the_failure_path_and_the_errors_run_through_the_mediator(mediator: Mediator, clock: FakeClock) -> None:
    added = mediator.send(
        AddCoupon(
            source="Pichau", code="PICH5", amount=Decimal("60.00"), recorded_by="victor", expires_on=date(2026, 12, 21)
        )
    )
    assert isinstance(added, Ok)
    assert mediator.send(MarkCouponFailed(added.value, "victor", "no checkout")) == Ok(None)
    assert mediator.send(AddCoupon(source="Pichau", code="pich5", amount=Decimal(5), recorded_by="v")) == Err(
        CouponAlreadyExists(added.value)
    )
    unknown = mediator.send(VerifyCoupon(uuid4(), "ana"))
    assert isinstance(unknown, Err)
    assert isinstance(unknown.error, CouponNotFound)
    clock.set(NOW + timedelta(days=5))
    assert mediator.send(VerifyCoupon(added.value, "ana")) == Err(CouponExpired(added.value))
    listed = mediator.send(ListCoupons(usable_only=True))
    assert listed == Ok(())


def test_the_stored_catalog_reads_what_the_commands_wrote(engine: Engine, mediator: Mediator) -> None:
    added = mediator.send(AddCoupon(source="Kabum", code="TATU10", percent=Decimal(10), recorded_by="victor"))
    assert isinstance(added, Ok)
    mediator.send(VerifyCoupon(added.value, "victor"))
    rule = CouponPriceBaseRule("Kabum", CouponPriceBase.CARD_PRICE)
    catalog = build_stored_coupon_catalog(engine, [rule])

    [coupon] = catalog.coupons_for(frozenset({OrderGroup("Kabum")}), NOW)

    assert coupon.verification is CouponVerification.VERIFIED
    assert catalog.coupons_for(frozenset({OrderGroup("Kabum")}), NOW + timedelta(days=8))[0].verification is (
        CouponVerification.UNVERIFIED
    )
    assert catalog.coupon_price_bases_for(frozenset({"Kabum"})) == (rule,)
    assert build_stored_coupon_catalog(engine).coupon_price_bases_for(frozenset({"Kabum"})) == ()


class StaticCouponProviders:
    def __init__(self, provider: CouponProvider) -> None:
        self._provider = provider
        self._info = CouponProviderInfo("pichau-promotions", "Pichau")

    def providers(self) -> tuple[CouponProviderInfo, ...]:
        return (self._info,)

    @contextmanager
    def open(self, provider_id: str) -> Iterator[CouponProvider]:
        yield self._provider


class OneCoupon:
    def fetch(self) -> Result[CouponsRead, CouponProviderFailure]:
        return Ok(CouponsRead((ScrapedCoupon("PICH5", ScrapedPercent(Decimal(5)), "5% em hardware", scoped=True),)))


def test_collect_coupons_runs_through_the_mediator_on_a_real_sqlite_file_and_lists_with_its_provenance(
    engine: Engine, clock: FakeClock
) -> None:
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), (), (), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
        coupon_providers=StaticCouponProviders(OneCoupon()),
    )

    collected = mediator.send(CollectCoupons())
    clock.set(NOW + timedelta(days=1))
    again = mediator.send(CollectCoupons(("pichau-promotions",)))
    listed = mediator.send(ListCoupons())

    assert isinstance(collected, Ok)
    assert [(report.added, report.seen_again) for report in collected.value.reports] == [(1, 0)]
    assert isinstance(again, Ok)
    assert [(report.added, report.seen_again) for report in again.value.reports] == [(0, 1)]
    assert isinstance(listed, Ok)
    [view] = listed.value
    assert (view.code, view.provenance, view.origin, view.verification) == (
        "PICH5",
        "scraped",
        "pichau-promotions",
        "unverified",
    )
    assert (view.first_seen_at, view.last_seen_at) == (NOW, NOW + timedelta(days=1))
    assert view.eligibility_known is False


def test_collect_coupons_is_registered_even_without_providers(mediator: Mediator) -> None:
    assert mediator.send(CollectCoupons()) == Ok(CouponsCollected(()))
    result = mediator.send(CollectCoupons(("pichau-promotions",)))
    assert isinstance(result, Ok)
    [report] = result.value.reports
    assert report.failure_kind == "unknown_provider"


def test_a_scraped_coupon_reaches_the_stored_catalog_as_unverified_even_when_the_discounts_registry_was_empty(
    engine: Engine, clock: FakeClock
) -> None:
    mediator = build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), (), (), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
        coupon_providers=StaticCouponProviders(OneCoupon()),
    )
    mediator.send(CollectCoupons())

    [coupon] = build_stored_coupon_catalog(engine).coupons_for(frozenset({OrderGroup("Pichau")}), NOW)

    assert coupon.verification is CouponVerification.UNVERIFIED


def test_build_coupon_providers_registers_the_pichau_promotions_provider(tmp_path: Path) -> None:
    providers = build_coupon_providers(BrowserSettings(tmp_path / "profiles"), clock=FakeClock(NOW))

    assert providers.providers() == (CouponProviderInfo("pichau-promotions", "Pichau"),)
