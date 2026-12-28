from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from cava.core.discounts.application.commands.collect_coupons import (
    CollectCoupons,
    CouponCollectionReport,
    CouponsCollected,
)
from cava.core.discounts.application.handlers.collect_coupons_handler import CollectCouponsHandler
from cava.core.discounts.application.ports.coupon_provider import (
    CouponProvider,
    CouponProviderFailure,
    CouponProviderInfo,
    CouponsRead,
    ScrapedAmount,
    ScrapedCoupon,
    ScrapedFreeShipping,
    ScrapedPercent,
)
from cava.core.discounts.domain.coupon import (
    AmountDiscount,
    Coupon,
    CouponProvenance,
    CouponVerificationState,
    FreeShippingDiscount,
    MinimumBase,
    PercentDiscount,
)
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE)
PICHAU = CouponProviderInfo("pichau-promotions", "Pichau")
OTHER = CouponProviderInfo("other-promotions", "Other")


def percent(code: str = "PICH5", value: int = 5, **terms: object) -> ScrapedCoupon:
    return ScrapedCoupon(code=code, discount=ScrapedPercent(Decimal(value)), terms=f"{value}% em hardware", **terms)  # type: ignore[arg-type]


class FakeProvider:
    def __init__(self, answer: Result[CouponsRead, CouponProviderFailure] | Exception) -> None:
        self.answer = answer
        self.fetches = 0

    def fetch(self) -> Result[CouponsRead, CouponProviderFailure]:
        self.fetches += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def read_of(*coupons: ScrapedCoupon, unreadable: int = 0) -> Result[CouponsRead, CouponProviderFailure]:
    return Ok(CouponsRead(coupons, unreadable))


class FakeProviders:
    def __init__(self, providers: dict[CouponProviderInfo, FakeProvider]) -> None:
        self.by_info = providers
        self.opened: list[str] = []
        self.released: list[str] = []

    def providers(self) -> tuple[CouponProviderInfo, ...]:
        return tuple(self.by_info)

    @contextmanager
    def open(self, provider_id: str) -> Iterator[CouponProvider]:
        self.opened.append(provider_id)
        try:
            yield next(provider for info, provider in self.by_info.items() if info.provider_id == provider_id)
        finally:
            self.released.append(provider_id)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(NOW)


@pytest.fixture
def repository() -> InMemoryCouponRepository:
    return InMemoryCouponRepository()


def collect(
    providers: FakeProviders,
    repository: InMemoryCouponRepository,
    clock: FakeClock,
    provider_ids: tuple[str, ...] | None = None,
) -> tuple[CouponCollectionReport, ...]:
    result = CollectCouponsHandler(providers, repository, clock).handle(CollectCoupons(provider_ids))
    assert isinstance(result, Ok)
    assert isinstance(result.value, CouponsCollected)
    return result.value.reports


def pichau_with(*coupons: ScrapedCoupon, unreadable: int = 0) -> FakeProviders:
    return FakeProviders({PICHAU: FakeProvider(read_of(*coupons, unreadable=unreadable))})


def stored_by_code(repository: InMemoryCouponRepository) -> dict[str, Coupon]:
    return {coupon.code.value: coupon for coupon in repository.list_all()}


def test_a_new_scraped_coupon_is_stored_unverified_with_its_provenance_and_first_event(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    [report] = collect(pichau_with(percent(scoped=True)), repository, clock)

    [coupon] = repository.list_all()
    assert report == CouponCollectionReport("pichau-promotions", "Pichau", 1, 0, 0, 0, 0, None, None)
    assert (coupon.source, coupon.seller, coupon.code.value) == ("Pichau", None, "PICH5")
    assert coupon.discount == PercentDiscount(Decimal(5))
    assert coupon.provenance is CouponProvenance.SCRAPED
    assert coupon.verification is CouponVerificationState.UNVERIFIED
    assert (coupon.origin, coupon.first_seen_at, coupon.last_seen_at) == ("pichau-promotions", NOW, NOW)
    assert (coupon.added_at, coupon.verified_at) == (NOW, None)
    [event] = repository.events_of([coupon.coupon_id])[coupon.coupon_id]
    assert (event.kind.value, event.by, event.at) == ("added", "scraper:pichau-promotions", NOW)


def test_a_coupon_limited_to_a_category_has_unknown_eligibility_and_no_product_ids(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    collect(pichau_with(percent(scoped=True)), repository, clock)

    [coupon] = repository.list_all()
    assert coupon.eligibility_known is False
    assert coupon.eligible_product_ids is None


def test_a_coupon_for_the_whole_site_has_known_eligibility(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    collect(pichau_with(percent("TATU10", 10, scoped=False)), repository, clock)

    [coupon] = repository.list_all()
    assert coupon.eligibility_known is True


def test_the_other_terms_of_a_scraped_coupon_are_the_documented_defaults(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    collect(pichau_with(percent()), repository, clock)

    [coupon] = repository.list_all()
    assert (coupon.stackable, coupon.multi_use, coupon.seller, coupon.cashback_provider) == (None, False, None, None)
    assert coupon.expires_at is None
    assert coupon.minimum is None


def test_each_discount_kind_a_minimum_and_an_expiry_are_carried_to_the_coupon(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    scraped = (
        ScrapedCoupon("CAP", ScrapedPercent(Decimal(10), Decimal(200)), "t"),
        ScrapedCoupon("AMOUNT", ScrapedAmount(Decimal("50.00")), "t"),
        ScrapedCoupon("FREE", ScrapedFreeShipping(), "t"),
        ScrapedCoupon(
            "MIN", ScrapedPercent(Decimal(10)), "t", minimum_amount=Decimal(500), expires_on=date(2026, 12, 31)
        ),
    )

    collect(pichau_with(*scraped), repository, clock)

    stored = stored_by_code(repository)
    assert isinstance(stored["CAP"].discount, PercentDiscount)
    assert stored["CAP"].discount.cap is not None
    assert stored["CAP"].discount.cap.amount == Decimal(200)
    assert isinstance(stored["AMOUNT"].discount, AmountDiscount)
    assert stored["FREE"].discount == FreeShippingDiscount()
    minimum = stored["MIN"].minimum
    assert minimum is not None
    assert (minimum.amount.amount, minimum.base) == (Decimal(500), MinimumBase.ELIGIBLE_ITEMS)
    assert stored["MIN"].expires_at == datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)


def test_collecting_the_same_page_the_next_day_stores_nothing_new_and_moves_last_seen(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = pichau_with(percent(scoped=True))
    collect(providers, repository, clock)
    clock.set(NOW + timedelta(days=1))

    [report] = collect(providers, repository, clock)

    [coupon] = repository.list_all()
    assert (report.added, report.seen_again, report.terms_changed) == (0, 1, 0)
    assert (coupon.first_seen_at, coupon.last_seen_at) == (NOW, NOW + timedelta(days=1))
    assert len(repository.events_of([coupon.coupon_id])[coupon.coupon_id]) == 1


def test_collecting_twice_in_the_same_minute_is_allowed(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    providers = pichau_with(percent())

    collect(providers, repository, clock)
    [report] = collect(providers, repository, clock)

    assert (report.added, report.seen_again) == (0, 1)
    assert len(repository.list_all()) == 1


def test_a_clock_that_goes_backwards_never_moves_last_seen_back(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = pichau_with(percent())
    clock.set(NOW + timedelta(days=2))
    collect(providers, repository, clock)
    clock.set(NOW + timedelta(days=1))

    collect(providers, repository, clock)

    [coupon] = repository.list_all()
    assert coupon.last_seen_at == NOW + timedelta(days=2)


def test_a_different_discount_on_the_page_keeps_the_stored_terms_counts_it_and_moves_last_seen(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    collect(pichau_with(percent(value=5)), repository, clock)
    clock.set(NOW + timedelta(days=1))

    [report] = collect(pichau_with(percent(value=10)), repository, clock)

    [coupon] = repository.list_all()
    assert coupon.discount == PercentDiscount(Decimal(5))
    assert (report.added, report.seen_again, report.terms_changed) == (0, 1, 1)
    assert coupon.last_seen_at == NOW + timedelta(days=1)


def test_a_different_minimum_counts_as_changed_terms(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    collect(pichau_with(percent()), repository, clock)

    [report] = collect(pichau_with(percent(minimum_amount=Decimal(500))), repository, clock)

    assert (report.seen_again, report.terms_changed) == (1, 1)
    [coupon] = repository.list_all()
    assert coupon.minimum is None


def test_the_same_terms_are_not_counted_as_changed(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    collect(pichau_with(percent(minimum_amount=Decimal(500))), repository, clock)

    [report] = collect(pichau_with(percent(minimum_amount=Decimal(500))), repository, clock)

    assert report.terms_changed == 0


def test_a_sighting_leaves_a_failed_coupon_failed_and_a_verified_one_verified(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = pichau_with(percent("FAILED1"), percent("VERIFIED1"))
    collect(providers, repository, clock)
    stored = stored_by_code(repository)
    repository.save(*stored["FAILED1"].mark_failed("victor", NOW, "no checkout"))
    verified = stored["VERIFIED1"].verify("ana", NOW + timedelta(hours=1))
    assert isinstance(verified, Ok)
    repository.save(*verified.value)
    clock.set(NOW + timedelta(days=1))

    [report] = collect(providers, repository, clock)

    after = stored_by_code(repository)
    assert (report.added, report.seen_again) == (0, 2)
    assert after["FAILED1"].verification is CouponVerificationState.FAILED
    assert after["VERIFIED1"].verification is CouponVerificationState.VERIFIED
    assert after["VERIFIED1"].verified_at == NOW + timedelta(hours=1)
    assert after["FAILED1"].last_seen_at == after["VERIFIED1"].last_seen_at == NOW + timedelta(days=1)
    kinds = [
        event.kind.value for event in repository.events_of([after["FAILED1"].coupon_id])[after["FAILED1"].coupon_id]
    ]
    assert kinds == ["added", "failed"]


def test_a_card_with_a_code_stored_as_expired_stores_a_new_coupon_and_leaves_the_old_one(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    collect(pichau_with(percent(expires_on=date(2026, 12, 29))), repository, clock)
    [old] = repository.list_all()
    clock.set(NOW + timedelta(days=3))

    [report] = collect(pichau_with(percent(value=10)), repository, clock)

    coupons = repository.list_all()
    assert (report.added, report.seen_again) == (1, 0)
    assert len(coupons) == 2
    assert repository.get(old.coupon_id) == old
    [new] = [coupon for coupon in coupons if coupon.coupon_id != old.coupon_id]
    assert new.discount == PercentDiscount(Decimal(10))
    assert new.first_seen_at == NOW + timedelta(days=3)


def test_a_card_whose_expiry_is_already_past_and_has_no_current_coupon_is_skipped_not_unreadable(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    [report] = collect(pichau_with(percent(expires_on=date(2026, 12, 27))), repository, clock)

    assert repository.list_all() == ()
    assert (report.added, report.expired_skipped, report.unreadable) == (0, 1, 0)


def test_the_last_day_of_the_expiry_is_still_stored(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    [report] = collect(pichau_with(percent(expires_on=date(2026, 12, 28))), repository, clock)

    assert (report.added, report.expired_skipped) == (1, 0)


def test_two_cards_with_the_same_code_give_the_first_one(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    [report] = collect(pichau_with(percent("pich5", 5), percent(" PICH5 ", 10)), repository, clock)

    [coupon] = repository.list_all()
    assert coupon.discount == PercentDiscount(Decimal(5))
    assert (report.added, report.seen_again, report.unreadable) == (1, 0, 0)


def test_the_same_code_at_two_sellers_is_two_coupons(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    [report] = collect(pichau_with(percent(seller="Loja A"), percent(seller="Loja B")), repository, clock)

    assert report.added == 2
    assert {coupon.seller for coupon in repository.list_all()} == {"Loja A", "Loja B"}


@pytest.mark.parametrize(
    "discount",
    [
        ScrapedPercent(Decimal(0)),
        ScrapedPercent(Decimal(100)),
        ScrapedPercent(Decimal(10), Decimal(0)),
        ScrapedAmount(Decimal(0)),
    ],
)
def test_a_discount_the_domain_refuses_is_an_unreadable_card_and_the_others_are_stored(
    discount: ScrapedPercent | ScrapedAmount, repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = pichau_with(ScrapedCoupon("BAD", discount, "t"), percent("GOOD"))

    [report] = collect(providers, repository, clock)

    assert [coupon.code.value for coupon in repository.list_all()] == ["GOOD"]
    assert (report.added, report.unreadable, report.failure_kind) == (1, 1, None)


@pytest.mark.parametrize("code", ["", "   ", "PICH 5"])
def test_a_blank_code_or_one_with_whitespace_is_an_unreadable_card_not_a_crash(
    code: str, repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    [report] = collect(pichau_with(percent(code), percent("GOOD")), repository, clock)

    assert [coupon.code.value for coupon in repository.list_all()] == ["GOOD"]
    assert (report.added, report.unreadable, report.failure_kind) == (1, 1, None)


def test_a_minimum_the_domain_refuses_is_unreadable(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    [report] = collect(pichau_with(percent(minimum_amount=Decimal(0))), repository, clock)

    assert repository.list_all() == ()
    assert report.unreadable == 1


def test_the_cards_the_provider_could_not_read_are_added_to_the_unreadable_count(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    [report] = collect(pichau_with(percent("GOOD"), percent("PICH 5"), unreadable=2), repository, clock)

    assert (report.added, report.unreadable) == (1, 3)


def test_a_provider_that_fails_stores_nothing_and_the_failure_is_in_its_report(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    failing = FakeProvider(Err(CouponProviderFailure("timeout", "took too long")))

    [report] = collect(FakeProviders({PICHAU: failing}), repository, clock)

    assert repository.list_all() == ()
    assert report == CouponCollectionReport("pichau-promotions", "Pichau", 0, 0, 0, 0, 0, "timeout", "took too long")


def test_a_failing_provider_changes_nothing_that_was_stored(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    collect(pichau_with(percent()), repository, clock)
    before = repository.list_all()
    clock.set(NOW + timedelta(days=1))

    collect(FakeProviders({PICHAU: FakeProvider(Err(CouponProviderFailure("unreadable", "x")))}), repository, clock)

    assert repository.list_all() == before


def test_a_provider_that_fails_does_not_stop_the_next_one(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = FakeProviders(
        {
            PICHAU: FakeProvider(Err(CouponProviderFailure("timeout", "took too long"))),
            OTHER: FakeProvider(read_of(percent("OTHER10", 10))),
        }
    )

    first, second = collect(providers, repository, clock)

    assert (first.provider_id, first.failure_kind) == ("pichau-promotions", "timeout")
    assert (second.provider_id, second.source, second.added, second.failure_kind) == (
        "other-promotions",
        "Other",
        1,
        None,
    )
    assert [(coupon.source, coupon.code.value) for coupon in repository.list_all()] == [("Other", "OTHER10")]


def test_a_provider_that_raises_is_reported_as_unexpected_and_the_next_one_still_runs(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = FakeProviders(
        {
            PICHAU: FakeProvider(RuntimeError("secret page content")),
            OTHER: FakeProvider(read_of(percent("OTHER10", 10))),
        }
    )

    first, second = collect(providers, repository, clock)

    assert (first.failure_kind, first.added) == ("unexpected", 0)
    assert "secret page content" not in (first.failure_detail or "")
    assert second.added == 1
    assert providers.released == ["pichau-promotions", "other-promotions"]


def test_a_provider_that_cannot_be_opened_is_unexpected_and_the_next_one_still_runs(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    class CannotOpen(FakeProviders):
        @contextmanager
        def open(self, provider_id: str) -> Iterator[CouponProvider]:
            if provider_id == "pichau-promotions":
                raise OSError("browser did not start")
            with super().open(provider_id) as provider:
                yield provider

    providers = CannotOpen({PICHAU: FakeProvider(read_of()), OTHER: FakeProvider(read_of(percent("OTHER10", 10)))})

    first, second = collect(providers, repository, clock)

    assert first.failure_kind == "unexpected"
    assert second.added == 1


def test_a_storage_error_on_one_provider_is_reported_and_the_next_one_still_runs(
    clock: FakeClock,
) -> None:
    class BrokenRepository(InMemoryCouponRepository):
        def add(self, coupon: Coupon, event: object) -> None:
            if coupon.source == "Pichau":
                raise RuntimeError("disk full")
            super().add(coupon, event)  # type: ignore[arg-type]

    repository = BrokenRepository()
    providers = FakeProviders({PICHAU: FakeProvider(read_of(percent())), OTHER: FakeProvider(read_of(percent("O1")))})

    first, second = collect(providers, repository, clock)

    assert (first.failure_kind, second.added) == ("unexpected", 1)


def test_the_provider_is_released_after_each_run(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    providers = pichau_with(percent())

    collect(providers, repository, clock)

    assert providers.opened == providers.released == ["pichau-promotions"]


def test_no_provider_ids_means_every_registered_provider_in_order(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = FakeProviders({PICHAU: FakeProvider(read_of()), OTHER: FakeProvider(read_of())})

    reports = collect(providers, repository, clock)

    assert [report.provider_id for report in reports] == ["pichau-promotions", "other-promotions"]


def test_provider_ids_select_only_those_providers(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    pichau, other = FakeProvider(read_of()), FakeProvider(read_of())
    providers = FakeProviders({PICHAU: pichau, OTHER: other})

    reports = collect(providers, repository, clock, ("other-promotions",))

    assert [report.provider_id for report in reports] == ["other-promotions"]
    assert (pichau.fetches, other.fetches) == (0, 1)


def test_an_unknown_provider_id_is_a_failed_report_and_the_known_ones_still_run(
    repository: InMemoryCouponRepository, clock: FakeClock
) -> None:
    providers = pichau_with(percent())

    unknown, known = collect(providers, repository, clock, ("nope", "pichau-promotions"))

    assert unknown.provider_id == "nope"
    assert unknown.failure_kind == "unknown_provider"
    assert (unknown.added, unknown.seen_again) == (0, 0)
    assert known.added == 1
    assert providers.opened == ["pichau-promotions"]


def test_an_empty_provider_selection_collects_nothing(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    provider = FakeProvider(read_of(percent()))

    assert collect(FakeProviders({PICHAU: provider}), repository, clock, ()) == ()
    assert provider.fetches == 0


def test_a_repeated_provider_id_is_collected_once(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    provider = FakeProvider(read_of(percent()))

    reports = collect(FakeProviders({PICHAU: provider}), repository, clock, ("pichau-promotions",) * 2)

    assert len(reports) == 1
    assert provider.fetches == 1


def test_no_registered_provider_gives_no_reports(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    assert collect(FakeProviders({}), repository, clock) == ()


def test_a_page_with_no_coupons_is_a_clean_empty_report(repository: InMemoryCouponRepository, clock: FakeClock) -> None:
    [report] = collect(pichau_with(), repository, clock)

    assert report == CouponCollectionReport("pichau-promotions", "Pichau", 0, 0, 0, 0, 0, None, None)
