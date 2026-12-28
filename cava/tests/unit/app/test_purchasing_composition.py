import uuid
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import build_collected_offer_catalog, build_mediator, build_recorded_shipping_estimates
from cava.app.database import create_database_engine, upgrade_database
from cava.core.collection.domain.source import Source, SourceId
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.discounts.application.commands.verify_coupon_used import UnknownCoupon, VerifyCouponUsed
from cava.core.planning.application.commands.replan_remaining import ReplanListNotFound, ReplanRemaining
from cava.core.planning.application.commands.replan_shopping_list import ReplanShoppingList, UnknownShoppingList
from cava.core.planning.domain.offer import ShippingBasis
from cava.core.planning.domain.source_shipping import SourceShippingEstimate
from cava.core.planning.domain.values import OrderGroup
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.purchasing.application.commands.dismiss_purchase_list import DismissPurchaseList, PurchaseListNotFound
from cava.core.purchasing.application.commands.errors import ListNotFound
from cava.core.purchasing.application.commands.mark_list_to_buy import MarkListToBuy
from cava.core.purchasing.application.commands.record_arrival import PurchaseNotFound, RecordArrival
from cava.core.purchasing.application.commands.record_purchase import PlanNotFound, RecordPurchase
from cava.core.purchasing.application.queries.get_purchase_status import GetPurchaseStatus, PurchaseListNotMarked
from cava.core.purchasing.application.queries.list_purchase_lists import ListPurchaseLists
from cava.core.purchasing.domain.purchase_list import PurchaseList
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_list_repository import (
    SqlitePurchaseListRepository,
)
from cava.core.purchasing.infrastructure.persistence.sqlite_purchase_repository import SqlitePurchaseRepository
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from tests.purchasing_world import NOW, a_purchase, sao_paulo


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


@pytest.fixture
def mediator(engine: Engine) -> Mediator:
    return build_mediator(
        engine=engine,
        clock=FakeClock(NOW),
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
    )


def test_every_purchase_tracking_request_has_a_handler_and_the_app_builds_from_an_empty_database(
    mediator: Mediator,
) -> None:
    unknown = uuid.uuid7()

    assert mediator.send(MarkListToBuy(unknown, "victor")) == Err(ListNotFound(unknown))
    assert mediator.send(DismissPurchaseList(unknown, "comprado fora", "victor")) == Err(PurchaseListNotFound(unknown))
    assert mediator.send(RecordPurchase(unknown, 1, Money.of("1.00"), "victor")) == Err(PlanNotFound(unknown))
    assert mediator.send(RecordArrival(unknown, date(2026, 12, 20), "victor")) == Err(PurchaseNotFound(unknown))
    assert mediator.send(GetPurchaseStatus(unknown)) == Err(PurchaseListNotMarked(unknown))
    assert mediator.send(ListPurchaseLists()) == Ok(())
    assert mediator.send(ListPurchaseLists(include_dismissed=True)) == Ok(())
    assert mediator.send(ReplanRemaining(unknown)) == Err(ReplanListNotFound(unknown))
    assert mediator.send(VerifyCouponUsed("Kabum", None, "TATU10", NOW, "victor")) == Err(
        UnknownCoupon("Kabum", None, "TATU10")
    )


def test_the_existing_full_replan_is_still_registered(mediator: Mediator) -> None:
    unknown = uuid.uuid7()

    assert mediator.send(ReplanShoppingList(unknown)) == Err(UnknownShoppingList(unknown))


def test_the_recorded_shipping_adapter_reads_the_purchases_of_the_database(engine: Engine) -> None:
    list_id = uuid.uuid7()
    purchase_list = PurchaseList.mark(list_id, "victor", NOW)
    SqlitePurchaseListRepository(engine).add(purchase_list)
    purchases = SqlitePurchaseRepository(engine)
    for number, fee in enumerate(("20.00", "30.00", "40.00"), start=1):
        purchase = a_purchase(
            shopping_list_id=list_id,
            order_number=number,
            placed_at=sao_paulo(10 + number),
            shipping_paid=fee,
            amount_paid="1000.00",
        )
        purchases.add_with_freeze(purchase, purchase_list.freeze(NOW))
    base = SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 5)

    adjusted = build_recorded_shipping_estimates(engine).adjusted({"Kabum": base})

    assert adjusted == {"Kabum": SourceShippingEstimate("Kabum", Money.of("30.00"), 2, 5)}


def test_the_collected_catalog_applies_the_adjuster_it_is_given_and_still_marks_an_estimate(engine: Engine) -> None:
    list_id = uuid.uuid7()
    purchase_list = PurchaseList.mark(list_id, "victor", NOW)
    SqlitePurchaseListRepository(engine).add(purchase_list)
    purchases = SqlitePurchaseRepository(engine)
    for number, fee in enumerate(("10.00", "10.00", "10.00"), start=1):
        purchases.add_with_freeze(
            a_purchase(
                shopping_list_id=list_id, order_number=number, placed_at=sao_paulo(10 + number), shipping_paid=fee
            ),
            purchase_list.freeze(NOW),
        )
    sources = [Source(SourceId("kabum"), "Kabum")]
    estimates = [SourceShippingEstimate("Kabum", Money.of("45.00"), 2, 5)]

    plain = build_collected_offer_catalog(engine, sources, [], estimates)
    adjusted = build_collected_offer_catalog(
        engine, sources, [], estimates, estimate_adjuster=build_recorded_shipping_estimates(engine)
    )

    group = frozenset({OrderGroup("Kabum")})
    [plain_rule] = plain.shipping_rules_for(group)
    [adjusted_rule] = adjusted.shipping_rules_for(group)
    assert plain_rule.fee == Money.of("45.00")
    assert adjusted_rule.fee == Money.of("10.00")
    assert (plain_rule.basis, adjusted_rule.basis) == (ShippingBasis.ESTIMATE, ShippingBasis.ESTIMATE)
