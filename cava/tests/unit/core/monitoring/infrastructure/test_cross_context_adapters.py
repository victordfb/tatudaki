import logging
from uuid import uuid7

import pytest

from cava.core.collection.application.commands.collect_offers import (
    CollectOffers,
    InvalidCollectionRequest,
    OffersCollected,
    SourceRunOutcome,
)
from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository
from cava.core.monitoring.application.ports.monitored_scope import SavedList
from cava.core.monitoring.application.ports.run_stages import CollectionRejected
from cava.core.monitoring.domain.monitoring_run import ListOutcome, SourceResult, SourceStatus
from cava.core.monitoring.domain.schedule import RunTimes
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.collection_offer_collection import CollectionOfferCollection
from cava.core.monitoring.infrastructure.identification_listing_identification import (
    IdentificationListingIdentification,
)
from cava.core.monitoring.infrastructure.identified_product_search_texts import IdentifiedProductSearchTexts
from cava.core.monitoring.infrastructure.in_memory import InMemoryWatchedProductRepository
from cava.core.monitoring.infrastructure.monitored_scope import CompositeMonitoredScope
from cava.core.monitoring.infrastructure.no_open_purchase_lists import NoOpenPurchaseLists
from cava.core.monitoring.infrastructure.planning_list_replanner import PlanningListReplanner
from cava.core.monitoring.infrastructure.planning_scope import PlanningSavedLists
from cava.core.monitoring.infrastructure.static_schedule_settings import StaticScheduleSettings
from cava.core.planning.application.commands.create_buy_plan import MissingShippingFees, PlanningFailed
from cava.core.planning.application.commands.replan_shopping_list import (
    ReplanShoppingList,
    ReplanShoppingListError,
    ShoppingListReplanned,
    UnknownShoppingList,
)
from cava.core.planning.application.queries.list_saved_shopping_lists import (
    ListSavedShoppingLists,
    SavedShoppingListView,
)
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.monitoring_world import sao_paulo


class Handler[Q, R, E]:
    def __init__(self, answer: Result[R, E]) -> None:
        self.answer = answer
        self.received: list[Q] = []

    def handle(self, request: Q) -> Result[R, E]:
        self.received.append(request)
        return self.answer


def outcome(source: str, status: str, **fields: object) -> SourceRunOutcome:
    values: dict[str, object] = {
        "run_id": uuid7(),
        "source": source,
        "status": status,
        "snapshots": 0,
        "suspect_snapshots": 0,
        "closed_listings": 0,
        "failed_reads": 0,
        "failure_kind": None,
        "failure_detail": None,
        "health": "healthy",
    }
    values.update(fields)
    return SourceRunOutcome(**values)  # type: ignore[arg-type]


def test_collection_maps_every_source_outcome_and_sends_the_searches() -> None:
    handler: Handler[CollectOffers, OffersCollected, InvalidCollectionRequest] = Handler(
        Ok(
            OffersCollected(
                (
                    outcome("Kabum", "completed", snapshots=5, suspect_snapshots=1, closed_listings=2, failed_reads=3),
                    outcome("Terabyte", "failed", failure_kind="timeout", failure_detail="slow", health="failing"),
                )
            )
        )
    )

    result = CollectionOfferCollection(handler).collect(("AMD 7600", "Intel 14900"))

    assert handler.received == [CollectOffers(searches=("AMD 7600", "Intel 14900"))]
    assert result == Ok(
        (
            SourceResult("Kabum", SourceStatus.COMPLETED, 5, 1, 2, 3, None, None, "healthy"),
            SourceResult("Terabyte", SourceStatus.FAILED, 0, 0, 0, 0, "timeout", "slow", "failing"),
        )
    )


def test_collection_turns_an_invalid_request_into_a_rejection() -> None:
    handler: Handler[CollectOffers, OffersCollected, InvalidCollectionRequest] = Handler(
        Err(InvalidCollectionRequest(("a search text is blank",)))
    )

    assert CollectionOfferCollection(handler).collect(("",)) == Err(CollectionRejected(("a search text is blank",)))


def test_identification_identifies_every_open_listing_without_naming_any() -> None:
    handler: Handler[IdentifyProduct, ListingsIdentified, UnknownListings] = Handler(Ok(ListingsIdentified(())))

    IdentificationListingIdentification(handler).identify_all()

    assert handler.received == [IdentifyProduct()]


def test_identification_that_reports_unknown_listings_is_an_error() -> None:
    handler: Handler[IdentifyProduct, ListingsIdentified, UnknownListings] = Handler(Err(UnknownListings((uuid7(),))))

    with pytest.raises(RuntimeError, match="unknown"):
        IdentificationListingIdentification(handler).identify_all()


def replanned() -> ShoppingListReplanned:
    return ShoppingListReplanned(
        uuid7(), uuid7(), Money.of("90.00"), Money.of("5.00"), Money.of("85.00"), None, False, True
    )


def test_a_replanned_list_carries_the_plan_id_total_and_completeness() -> None:
    answer = replanned()
    handler: Handler[ReplanShoppingList, ShoppingListReplanned, ReplanShoppingListError] = Handler(Ok(answer))
    saved = SavedList(answer.shopping_list_id, "Upgrade", ())

    result = PlanningListReplanner(handler).replan(saved)

    assert handler.received == [ReplanShoppingList(answer.shopping_list_id)]
    assert (result.outcome, result.buy_plan_id, result.real_total, result.is_complete, result.name) == (
        ListOutcome.REPLANNED,
        answer.buy_plan_id,
        Money.of("85.00"),
        False,
        "Upgrade",
    )


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (MissingShippingFees(("Kabum",)), "missing_shipping_fees"),
        (PlanningFailed("infeasible"), "planning_failed"),
        (UnknownShoppingList(uuid7()), "unknown_shopping_list"),
    ],
)
def test_a_planning_error_is_a_failed_list_with_its_kind_and_message(error: ReplanShoppingListError, kind: str) -> None:
    handler: Handler[ReplanShoppingList, ShoppingListReplanned, ReplanShoppingListError] = Handler(Err(error))
    saved = SavedList(uuid7(), "Upgrade", ())

    result = PlanningListReplanner(handler).replan(saved)

    assert (result.outcome, result.failure_kind, result.failure_detail) == (ListOutcome.FAILED, kind, error.message)
    assert (result.buy_plan_id, result.real_total) == (None, None)


def test_saved_lists_come_oldest_first_with_their_product_ids() -> None:
    newest_id, oldest_id, product = uuid7(), uuid7(), uuid7()
    handler: Handler[ListSavedShoppingLists, tuple[SavedShoppingListView, ...], object] = Handler(
        Ok(
            (
                SavedShoppingListView(newest_id, "Newest", (str(product),)),
                SavedShoppingListView(oldest_id, "Oldest", ()),
            )
        )
    )

    saved = PlanningSavedLists(handler).saved_lists()  # type: ignore[arg-type]

    assert saved == (SavedList(oldest_id, "Oldest", ()), SavedList(newest_id, "Newest", (product,)))


def test_a_product_id_that_is_not_a_cava_product_is_left_out_with_a_warning(caplog: pytest.LogCaptureFixture) -> None:
    list_id, product = uuid7(), uuid7()
    handler: Handler[ListSavedShoppingLists, tuple[SavedShoppingListView, ...], object] = Handler(
        Ok((SavedShoppingListView(list_id, "Upgrade", ("ryzen-5-7600", str(product))),))
    )

    with caplog.at_level(logging.WARNING):
        saved = PlanningSavedLists(handler).saved_lists()  # type: ignore[arg-type]

    assert saved == (SavedList(list_id, "Upgrade", (product,)),)
    assert "ryzen-5-7600" in caplog.text


def test_the_search_text_of_a_product_is_brand_and_model_else_brand_and_mpn_else_gtin_else_name() -> None:
    products = InMemoryProductRepository()
    by_model = Product(ProductId.new(), "Ryzen", ProductIdentifiers.from_texts((), "AMD", "7600", "100-1"))
    by_mpn = Product(ProductId.new(), "Ryzen X", ProductIdentifiers.from_texts((), "AMD", mpn="100-2"))
    by_gtin = Product(ProductId.new(), "Fan", ProductIdentifiers.from_texts(("0730143314442",)))
    by_name = Product(ProductId.new(), "  Cabo  ")
    for product in (by_model, by_mpn, by_gtin, by_name):
        assert products.add(product) == Ok(None)

    texts = IdentifiedProductSearchTexts(products).texts_for(
        (by_name.product_id.value, by_model.product_id.value, by_gtin.product_id.value, by_mpn.product_id.value)
    )

    assert texts == ("Cabo", "AMD 7600", "0730143314442", "AMD 100-2")


def test_an_unknown_product_has_no_search_text_and_a_warning_and_the_others_go_on(
    caplog: pytest.LogCaptureFixture,
) -> None:
    products = InMemoryProductRepository()
    known = Product(ProductId.new(), "Cabo")
    products.add(known)
    unknown = uuid7()

    with caplog.at_level(logging.WARNING):
        texts = IdentifiedProductSearchTexts(products).texts_for((unknown, known.product_id.value))

    assert texts == ("Cabo",)
    assert str(unknown) in caplog.text


def test_the_scope_is_the_watched_products_the_saved_lists_and_the_purchase_list_seam() -> None:
    watched = InMemoryWatchedProductRepository()
    older, newer = uuid7(), uuid7()
    watched.watch(WatchedProduct(newer, sao_paulo(27, 10)))
    watched.watch(WatchedProduct(older, sao_paulo(27, 9)))
    saved = SavedList(uuid7(), "Upgrade", (uuid7(),))
    purchase = uuid7()

    class Saved:
        def saved_lists(self) -> tuple[SavedList, ...]:
            return (saved,)

    class Purchases:
        def product_ids(self) -> tuple[object, ...]:
            return (purchase,)

    scope = CompositeMonitoredScope(watched, Saved(), Purchases())  # type: ignore[arg-type]

    assert scope.watched_product_ids() == (older, newer)
    assert scope.saved_lists() == (saved,)
    assert scope.open_purchase_list_product_ids() == (purchase,)


def test_there_are_no_open_purchase_lists_until_the_purchase_lists_arrive() -> None:
    assert NoOpenPurchaseLists().product_ids() == ()


def test_the_static_settings_give_back_their_run_times() -> None:
    times = RunTimes.default()

    assert StaticScheduleSettings(times).run_times() is times
