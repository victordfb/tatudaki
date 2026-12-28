from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from cava.app.database import create_database_engine, upgrade_database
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
from cava.core.discounts.infrastructure.persistence.sqlite_coupon_repository import SqliteCouponRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Ok

NOW = datetime(2026, 12, 20, 10, 0, tzinfo=BUSINESS_TIME_ZONE)
LAST = datetime(2026, 12, 31, 23, 59, 59, 999999, tzinfo=BUSINESS_TIME_ZONE)


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def repository(engine: Engine) -> SqliteCouponRepository:
    return SqliteCouponRepository(engine)


def new_coupon(
    code: str = "TATU10",
    source: str = "Kabum",
    discount: CouponDiscount | None = None,
    now: datetime = NOW,
    **terms: object,
) -> tuple[Coupon, CouponEvent]:
    return Coupon.add(
        **{
            "source": source,
            "code": CouponCode(code),
            "discount": discount or PercentDiscount(Decimal(10)),
            "now": now,
            "by": "victor",
            **terms,
        }  # type: ignore[arg-type]
    )


def test_a_coupon_with_every_field_is_read_back_equal(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon(
        discount=PercentDiscount(Decimal("12.5"), Money.of("200.00")),
        seller="Loja A",
        minimum=CouponMinimum(Money.of("1000.00"), MinimumBase.WHOLE_ORDER),
        eligible_product_ids=frozenset({"ryzen", "fan", "ssd"}),
        eligibility_known=False,
        stackable=False,
        multi_use=True,
        expires_at=LAST,
        cashback_provider="Méliuz",
        provenance=CouponProvenance.SCRAPED,
    )
    result = coupon.verify("ana", NOW + timedelta(hours=1))
    assert isinstance(result, Ok)
    verified, verify_event = result.value
    repository.add(coupon, event)
    repository.save(verified, verify_event)

    stored = repository.get(coupon.coupon_id)

    assert stored == verified
    assert stored is not None
    assert stored.expires_at == LAST
    assert stored.eligible_product_ids == frozenset({"ryzen", "fan", "ssd"})
    assert stored.verified_at == NOW + timedelta(hours=1)


@pytest.mark.parametrize(
    "discount",
    [
        PercentDiscount(Decimal(10)),
        PercentDiscount(Decimal("0.5"), Money.of("1.00")),
        AmountDiscount(Money.of("150.00")),
        FreeShippingDiscount(),
    ],
)
@pytest.mark.parametrize("minimum", [None, *[CouponMinimum(Money.of("99.90"), base) for base in MinimumBase]])
def test_each_discount_kind_and_minimum_base_round_trips(
    discount: CouponDiscount, minimum: CouponMinimum | None, repository: SqliteCouponRepository
) -> None:
    coupon, event = new_coupon(discount=discount, minimum=minimum)
    repository.add(coupon, event)

    assert repository.get(coupon.coupon_id) == coupon


@pytest.mark.parametrize("stackable", [None, True, False])
def test_stackable_unknown_yes_and_no_survive(stackable: bool | None, repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon(stackable=stackable)
    repository.add(coupon, event)

    stored = repository.get(coupon.coupon_id)

    assert stored is not None
    assert stored.stackable is stackable


@pytest.mark.parametrize("provenance", list(CouponProvenance))
def test_each_provenance_round_trips(provenance: CouponProvenance, repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon(provenance=provenance)
    repository.add(coupon, event)

    stored = repository.get(coupon.coupon_id)

    assert stored is not None
    assert stored.provenance is provenance
    assert stored.verification is CouponVerificationState.UNVERIFIED


def test_a_failed_coupon_keeps_its_verified_at(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon()
    repository.add(coupon, event)
    result = coupon.verify("ana", NOW)
    assert isinstance(result, Ok)
    repository.save(*result.value)
    failed, failed_event = result.value[0].mark_failed("victor", NOW + timedelta(hours=1), "no checkout")
    repository.save(failed, failed_event)

    stored = repository.get(coupon.coupon_id)

    assert stored is not None
    assert stored.verification is CouponVerificationState.FAILED
    assert stored.verified_at == NOW
    assert stored.verified_until is None


def test_an_unknown_coupon_is_none_and_saving_it_fails(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon()

    assert repository.get(coupon.coupon_id) is None
    with pytest.raises(ValueError, match="never added"):
        repository.save(coupon, event)


def test_adding_stores_the_coupon_and_its_first_event_together(
    repository: SqliteCouponRepository, engine: Engine
) -> None:
    coupon, event = new_coupon()

    repository.add(coupon, event)

    assert repository.events_of([coupon.coupon_id]) == {coupon.coupon_id: (event,)}
    with pytest.raises(Exception):  # noqa: B017, PT011 - the primary key refuses a second add
        repository.add(coupon, event)
    assert len(repository.events_of([coupon.coupon_id])[coupon.coupon_id]) == 1


def test_a_failing_event_insert_rolls_the_state_back(repository: SqliteCouponRepository, engine: Engine) -> None:
    coupon, event = new_coupon()
    repository.add(coupon, event)
    verified = coupon.verify("ana", NOW)
    assert isinstance(verified, Ok)
    state, _ = verified.value
    bad_event = CouponEvent(UUID(int=0), CouponEventKind.VERIFIED, NOW, "ana")

    with pytest.raises(Exception):  # noqa: B017, PT011 - the event's coupon does not exist
        repository.save(state, bad_event)

    assert repository.get(coupon.coupon_id) == coupon
    assert len(repository.events_of([coupon.coupon_id])[coupon.coupon_id]) == 1


def test_events_come_oldest_first_with_insertion_order_as_tie_break(repository: SqliteCouponRepository) -> None:
    coupon, added = new_coupon()
    repository.add(coupon, added)
    failed_1, event_1 = coupon.mark_failed("a", NOW + timedelta(hours=1), "first")
    failed_2, event_2 = failed_1.mark_failed("b", NOW + timedelta(hours=1), "second")
    repository.save(failed_2, event_2)  # inserted before event_1, same instant
    repository.save(failed_1, event_1)
    earlier_verify = coupon.verify("c", NOW + timedelta(minutes=30))
    assert isinstance(earlier_verify, Ok)
    repository.save(*earlier_verify.value)  # inserted last, but happened earlier than the failures

    events = repository.events_of([coupon.coupon_id])[coupon.coupon_id]

    assert [(event.kind, event.by) for event in events] == [
        (CouponEventKind.ADDED, "victor"),
        (CouponEventKind.VERIFIED, "c"),
        (CouponEventKind.FAILED, "b"),
        (CouponEventKind.FAILED, "a"),
    ]
    assert events[2].note == "second"


def test_events_of_several_coupons_and_of_a_coupon_without_events(repository: SqliteCouponRepository) -> None:
    one, one_event = new_coupon("ONE")
    two, two_event = new_coupon("TWO")
    repository.add(one, one_event)
    repository.add(two, two_event)
    unknown = CouponId.new()

    events = repository.events_of([one.coupon_id, two.coupon_id, unknown])

    assert events == {one.coupon_id: (one_event,), two.coupon_id: (two_event,), unknown: ()}
    assert repository.events_of([]) == {}


def test_events_keep_their_note_and_instant(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon()
    repository.add(coupon, event)
    failed, failed_event = coupon.mark_failed("victor", NOW + timedelta(hours=1), "no checkout")
    repository.save(failed, failed_event)

    [added, stored_failure] = repository.events_of([coupon.coupon_id])[coupon.coupon_id]

    assert added == event
    assert stored_failure == failed_event
    assert stored_failure.at == NOW + timedelta(hours=1)
    assert stored_failure.note == "no checkout"


def test_find_current_matches_source_seller_and_code(repository: SqliteCouponRepository) -> None:
    plain, plain_event = new_coupon("A", "Kabum")
    seller, seller_event = new_coupon("A", "Kabum", seller="Loja A")
    other, other_event = new_coupon("A", "Pichau")
    for coupon, event in ((plain, plain_event), (seller, seller_event), (other, other_event)):
        repository.add(coupon, event)

    assert repository.find_current("Kabum", None, CouponCode("a"), NOW) == plain
    assert repository.find_current("Kabum", "Loja A", CouponCode("A"), NOW) == seller
    assert repository.find_current("Pichau", None, CouponCode("A"), NOW) == other
    assert repository.find_current("Kabum", "Loja B", CouponCode("A"), NOW) is None
    assert repository.find_current("Kabum", None, CouponCode("B"), NOW) is None
    assert repository.find_current("Terabyte", None, CouponCode("A"), NOW) is None


def test_find_current_skips_expired_coupons_and_finds_the_current_one(repository: SqliteCouponRepository) -> None:
    old, old_event = new_coupon("A", expires_at=LAST - timedelta(days=30))
    current, current_event = new_coupon("A", now=NOW + timedelta(days=1))
    repository.add(old, old_event)
    repository.add(current, current_event)

    assert repository.find_current("Kabum", None, CouponCode("A"), LAST - timedelta(days=30)) in (old, current)
    assert repository.find_current("Kabum", None, CouponCode("A"), NOW + timedelta(days=2)) == current
    expired_only = new_coupon("B", expires_at=NOW)
    repository.add(*expired_only)
    assert repository.find_current("Kabum", None, CouponCode("B"), NOW) == expired_only[0]
    assert repository.find_current("Kabum", None, CouponCode("B"), NOW + timedelta(microseconds=1)) is None


def test_list_all_returns_everything_in_a_stable_order(repository: SqliteCouponRepository) -> None:
    assert repository.list_all() == ()
    coupons = [
        new_coupon("B", "Pichau"),
        new_coupon("A", "Kabum", seller="Loja A"),
        new_coupon("A", "Kabum"),
        new_coupon("C", "Kabum"),
    ]
    for coupon, event in coupons:
        repository.add(coupon, event)

    listed = repository.list_all()

    assert {coupon.coupon_id for coupon in listed} == {coupon.coupon_id for coupon, _ in coupons}
    assert [(coupon.source, coupon.seller, coupon.code.value) for coupon in listed] == [
        ("Kabum", None, "A"),
        ("Kabum", None, "C"),
        ("Kabum", "Loja A", "A"),
        ("Pichau", None, "B"),
    ]


def test_eligible_products_are_stored_without_a_foreign_key(repository: SqliteCouponRepository, engine: Engine) -> None:
    coupon, event = new_coupon(eligible_product_ids=frozenset({"unknown-product"}))

    repository.add(coupon, event)

    with engine.connect() as connection:
        rows = connection.execute(text("SELECT coupon_id, product_id FROM coupon_eligible_products")).all()
    assert [tuple(row) for row in rows] == [(str(coupon.coupon_id.value), "unknown-product")]
    stored = repository.get(coupon.coupon_id)
    assert stored is not None
    assert stored.eligible_product_ids == frozenset({"unknown-product"})


def test_a_coupon_without_eligible_products_stores_none_and_reads_none(
    repository: SqliteCouponRepository, engine: Engine
) -> None:
    coupon, event = new_coupon()
    repository.add(coupon, event)

    with engine.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM coupon_eligible_products")).scalar_one() == 0
    stored = repository.get(coupon.coupon_id)
    assert stored is not None
    assert stored.eligible_product_ids is None


def test_a_coupon_is_never_deleted_by_the_repository_code() -> None:
    import inspect

    from cava.core.discounts.infrastructure.persistence import sqlite_coupon_repository

    source = inspect.getsource(sqlite_coupon_repository).lower()

    assert "delete" not in source
    assert ".drop" not in source


def test_origin_and_the_seen_times_survive_the_round_trip(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon(provenance=CouponProvenance.SCRAPED, origin="pichau-promotions", seen_at=NOW)
    repository.add(coupon, event)

    stored = repository.get(coupon.coupon_id)

    assert stored == coupon
    assert stored is not None
    assert (stored.origin, stored.first_seen_at, stored.last_seen_at) == ("pichau-promotions", NOW, NOW)
    assert repository.list_all() == (coupon,)


def test_a_coupon_added_by_hand_has_no_origin_and_no_seen_times(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon()
    repository.add(coupon, event)

    stored = repository.get(coupon.coupon_id)

    assert stored is not None
    assert (stored.origin, stored.first_seen_at, stored.last_seen_at) == (None, None, None)


def test_a_sighting_moves_only_last_seen_and_writes_no_event(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon(origin="pichau-promotions", seen_at=NOW)
    repository.add(coupon, event)
    later = NOW + timedelta(days=1)

    repository.record_sighting(coupon.coupon_id, later)

    stored = repository.get(coupon.coupon_id)
    assert stored == replace(coupon, last_seen_at=later)
    assert repository.events_of([coupon.coupon_id]) == {coupon.coupon_id: (event,)}
    assert len(repository.list_all()) == 1


def test_a_sighting_never_moves_last_seen_back(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon(origin="pichau-promotions", seen_at=NOW)
    repository.add(coupon, event)
    repository.record_sighting(coupon.coupon_id, NOW + timedelta(days=2))

    repository.record_sighting(coupon.coupon_id, NOW + timedelta(days=1))

    stored = repository.get(coupon.coupon_id)
    assert stored is not None
    assert (stored.first_seen_at, stored.last_seen_at) == (NOW, NOW + timedelta(days=2))


def test_a_sighting_of_a_coupon_never_seen_sets_both_times(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon()
    repository.add(coupon, event)

    repository.record_sighting(coupon.coupon_id, NOW)

    stored = repository.get(coupon.coupon_id)
    assert stored is not None
    assert (stored.first_seen_at, stored.last_seen_at) == (NOW, NOW)


def test_a_sighting_keeps_a_verified_and_a_failed_coupon_as_they_are(repository: SqliteCouponRepository) -> None:
    coupon, event = new_coupon(origin="pichau-promotions", seen_at=NOW)
    repository.add(coupon, event)
    result = coupon.verify("ana", NOW)
    assert isinstance(result, Ok)
    repository.save(*result.value)
    other, other_event = new_coupon(code="OTHER", origin="pichau-promotions", seen_at=NOW)
    repository.add(other, other_event)
    repository.save(*other.mark_failed("victor", NOW, "no checkout"))
    later = NOW + timedelta(days=1)

    repository.record_sighting(coupon.coupon_id, later)
    repository.record_sighting(other.coupon_id, later)

    verified, failed = repository.get(coupon.coupon_id), repository.get(other.coupon_id)
    assert verified is not None
    assert failed is not None
    assert (verified.verification, verified.verified_at, verified.last_seen_at) == (
        CouponVerificationState.VERIFIED,
        NOW,
        later,
    )
    assert (failed.verification, failed.last_seen_at) == (CouponVerificationState.FAILED, later)


def test_a_sighting_of_an_unknown_coupon_fails(repository: SqliteCouponRepository) -> None:
    with pytest.raises(ValueError, match="never added"):
        repository.record_sighting(CouponId.new(), NOW)
