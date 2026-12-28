from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

from cava.core.discounts.application.commands.add_coupon import AddCoupon
from cava.core.discounts.application.commands.mark_coupon_failed import MarkCouponFailed
from cava.core.discounts.application.commands.verify_coupon import VerifyCoupon
from cava.core.discounts.application.handlers.add_coupon_handler import AddCouponHandler
from cava.core.discounts.application.handlers.list_coupons_handler import ListCouponsHandler
from cava.core.discounts.application.handlers.mark_coupon_failed_handler import MarkCouponFailedHandler
from cava.core.discounts.application.handlers.verify_coupon_handler import VerifyCouponHandler
from cava.core.discounts.application.queries.list_coupons import CouponEventView, CouponView, ListCoupons
from cava.core.discounts.domain.coupon import Coupon, CouponCode, CouponProvenance, PercentDiscount
from cava.core.discounts.infrastructure.in_memory import InMemoryCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)


def add(repository: InMemoryCouponRepository, clock: FakeClock, **terms: Any) -> Any:
    defaults: dict[str, Any] = {"source": "Kabum", "code": "TATU10", "percent": Decimal("10"), "recorded_by": "victor"}
    result = AddCouponHandler(repository, clock).handle(AddCoupon(**(defaults | terms)))
    assert isinstance(result, Ok)
    return result.value


def listed(repository: InMemoryCouponRepository, clock: FakeClock, **filters: Any) -> tuple[CouponView, ...]:
    result = ListCouponsHandler(repository, clock).handle(ListCoupons(**filters))
    assert isinstance(result, Ok)
    return result.value


def test_nothing_is_listed_for_an_empty_store(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    assert listed(repository, clock) == ()


def test_a_coupon_is_listed_with_its_terms_provenance_and_history(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon_id = add(
        repository,
        clock,
        cap=Decimal("200.00"),
        seller="Loja A",
        minimum_amount=Decimal("1000.00"),
        minimum_base="eligible_items",
        eligible_product_ids=frozenset({"ryzen"}),
        eligibility_known=False,
        stackable=False,
        multi_use=True,
        expires_on=date(2026, 12, 31),
        cashback_provider="Méliuz",
    )

    [view] = listed(repository, clock)

    assert view.coupon_id == coupon_id
    assert (view.source, view.seller, view.code) == ("Kabum", "Loja A", "TATU10")
    assert view.provenance == "manual"
    assert view.discount_kind == "percent"
    assert (view.percent, view.cap, view.amount) == (Decimal("10"), Decimal("200.00"), None)
    assert (view.minimum_amount, view.minimum_base) == (Decimal("1000.00"), "eligible_items")
    assert view.eligible_product_ids == frozenset({"ryzen"})
    assert view.eligibility_known is False
    assert view.stackable is False
    assert view.multi_use is True
    assert view.expires_at == datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)
    assert view.is_expired is False
    assert view.cashback_provider == "Méliuz"
    assert view.verification == "unverified"
    assert (view.verified_at, view.verified_until) == (None, None)
    assert view.added_at == NOW
    assert view.history == (CouponEventView("added", NOW, "victor", None),)


def test_discount_kinds_are_told_apart(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    add(repository, clock, code="A", percent=None, amount=Decimal("50.00"))
    add(repository, clock, code="B", percent=None, discount_kind="free_shipping")

    amount, free = listed(repository, clock)

    assert (amount.discount_kind, amount.amount, amount.percent) == ("amount", Decimal("50.00"), None)
    assert (free.discount_kind, free.amount, free.percent, free.cap) == ("free_shipping", None, None, None)


def test_verification_is_shown_as_of_now_with_dates(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add(repository, clock)
    VerifyCouponHandler(repository, clock).handle(VerifyCoupon(coupon_id, "ana"))

    [fresh] = listed(repository, clock)
    clock.set(NOW + timedelta(days=7))
    [on_the_last_instant] = listed(repository, clock)
    clock.set(NOW + timedelta(days=7, microseconds=1))
    [lapsed] = listed(repository, clock)

    assert fresh.verification == "verified"
    assert on_the_last_instant.verification == "verified"
    assert (fresh.verified_at, fresh.verified_until) == (NOW, NOW + timedelta(days=7))
    assert lapsed.verification == "unverified"
    assert (lapsed.verified_at, lapsed.verified_until) == (NOW, NOW + timedelta(days=7))


def test_a_failed_coupon_is_listed_as_failed(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    coupon_id = add(repository, clock)
    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(coupon_id, "victor", "no checkout"))

    [view] = listed(repository, clock)

    assert view.verification == "failed"
    assert view.history[-1] == CouponEventView("failed", NOW, "victor", "no checkout")


def test_expired_and_failed_coupons_are_listed_by_default_and_flagged(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    add(repository, clock, code="OLD", expires_on=date(2026, 12, 20))
    failed = add(repository, clock, code="BAD")
    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(failed, "victor"))
    clock.set(datetime(2026, 12, 21, 0, 0, tzinfo=BUSINESS_TIME_ZONE))

    by_code = {view.code: view for view in listed(repository, clock)}

    assert by_code["OLD"].is_expired is True
    assert by_code["BAD"].is_expired is False
    assert by_code["BAD"].verification == "failed"


def test_the_expiry_day_is_not_expired_until_the_next_day(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    add(repository, clock, expires_on=date(2026, 12, 20))
    clock.set(datetime(2026, 12, 20, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE))

    [still] = listed(repository, clock)
    clock.set(datetime(2026, 12, 21, 0, 0, tzinfo=BUSINESS_TIME_ZONE))
    [gone] = listed(repository, clock)

    assert still.is_expired is False
    assert gone.is_expired is True


def test_the_source_filter_keeps_only_that_source(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    add(repository, clock, source="Kabum", code="A")
    add(repository, clock, source="Pichau", code="B")

    assert [view.code for view in listed(repository, clock, source="Kabum")] == ["A"]
    assert [view.code for view in listed(repository, clock, source="Pichau")] == ["B"]
    assert listed(repository, clock, source="Terabyte") == ()


def test_usable_only_leaves_out_expired_and_failed_but_keeps_lapsed_and_unverified(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    add(repository, clock, code="EXPIRED", expires_on=date(2026, 12, 20))
    failed = add(repository, clock, code="FAILED")
    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(failed, "victor"))
    lapsed = add(repository, clock, code="LAPSED")
    VerifyCouponHandler(repository, clock).handle(VerifyCoupon(lapsed, "victor"))
    add(repository, clock, code="UNVERIFIED")
    clock.set(NOW + timedelta(days=10))
    fresh = add(repository, clock, code="FRESH")
    VerifyCouponHandler(repository, clock).handle(VerifyCoupon(fresh, "victor"))

    usable = listed(repository, clock, usable_only=True)

    assert {view.code: view.verification for view in usable} == {
        "FRESH": "verified",
        "LAPSED": "unverified",
        "UNVERIFIED": "unverified",
    }
    assert {view.code for view in listed(repository, clock)} == {"EXPIRED", "FAILED", "LAPSED", "UNVERIFIED", "FRESH"}


def test_the_filters_combine(clock: FakeClock, repository: InMemoryCouponRepository) -> None:
    add(repository, clock, source="Kabum", code="A")
    failed = add(repository, clock, source="Kabum", code="B")
    MarkCouponFailedHandler(repository, clock).handle(MarkCouponFailed(failed, "victor"))
    add(repository, clock, source="Pichau", code="C")

    assert [view.code for view in listed(repository, clock, source="Kabum", usable_only=True)] == ["A"]


def test_the_order_is_source_then_seller_with_none_first_then_code_then_added_time(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    add(repository, clock, source="Pichau", code="Z")
    add(repository, clock, source="Kabum", seller="Loja B", code="A")
    add(repository, clock, source="Kabum", seller="Loja A", code="B")
    add(repository, clock, source="Kabum", code="C")
    add(repository, clock, source="Kabum", code="A", expires_on=date(2026, 12, 21))
    clock.set(NOW + timedelta(days=3))
    add(repository, clock, source="Kabum", code="A", percent=Decimal("20"))

    order = [(view.source, view.seller, view.code, view.added_at) for view in listed(repository, clock)]

    assert [entry[:3] for entry in order] == [
        ("Kabum", None, "A"),
        ("Kabum", None, "A"),
        ("Kabum", None, "C"),
        ("Kabum", "Loja A", "B"),
        ("Kabum", "Loja B", "A"),
        ("Pichau", None, "Z"),
    ]
    assert order[0][3] <= order[1][3]


def test_a_coupon_added_by_hand_shows_no_origin_and_no_seen_times(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    add(repository, clock)

    [view] = listed(repository, clock)

    assert (view.origin, view.first_seen_at, view.last_seen_at) == (None, None, None)


def test_a_scraped_coupon_shows_its_origin_and_first_and_last_seen(
    clock: FakeClock, repository: InMemoryCouponRepository
) -> None:
    coupon, event = Coupon.add(
        source="Pichau",
        code=CouponCode("PICH5"),
        discount=PercentDiscount(Decimal(5)),
        now=NOW,
        by="scraper:pichau-promotions",
        provenance=CouponProvenance.SCRAPED,
        origin="pichau-promotions",
        seen_at=NOW,
    )
    repository.add(coupon, event)
    later = NOW + timedelta(days=1)
    repository.record_sighting(coupon.coupon_id, later)

    [view] = listed(repository, clock)

    assert view.provenance == "scraped"
    assert (view.origin, view.first_seen_at, view.last_seen_at) == ("pichau-promotions", NOW, later)
