from datetime import datetime, timedelta

import pytest

from cava.core.identification.application.commands.identify_product import (
    IdentifyProduct,
    ListingsIdentified,
    UnknownListings,
)
from cava.core.identification.application.commands.resolve_products import RequestedItem, ResolvedLine, ResolveProducts
from cava.core.identification.application.handlers.resolve_products_handler import ResolveProductsHandler
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import BrandedMpn, Gtin, ProductIdentifiers
from cava.core.identification.infrastructure.codes_product_matcher import CodesProductMatcher
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository
from cava.core.identification.infrastructure.monitoring_product_watch import MonitoringProductWatch
from cava.core.monitoring.domain.watched_product import WatchedProduct
from cava.core.monitoring.infrastructure.in_memory import InMemoryWatchedProductRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok, Result

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
EAN_1, EAN_2, NEW_EAN, OTHER_NEW_EAN = "0730143314442", "4006381333931", "4711081234562", "5901234123457"
INVALID_EAN = "4711081234567"


def a_product(
    name: str, *gtins: str, brand: str | None = None, model: str | None = None, mpn: str | None = None
) -> Product:
    return Product(ProductId.new(), name, ProductIdentifiers.from_texts(gtins, brand, model, mpn))


RYZEN = a_product("Ryzen", EAN_1, brand="AMD", mpn="100-1")
CORE = a_product("Core", EAN_2, brand="Intel", model="Core i5", mpn="BX-2")


class RacingProducts(InMemoryProductRepository):
    """Other threads add `rivals` just before the next product is added."""

    def __init__(self) -> None:
        super().__init__()
        self.added: list[Product] = []
        self.rivals: tuple[Product, ...] = ()

    def add(self, product: Product) -> Result[None, CodeAlreadyTaken]:
        rivals, self.rivals = self.rivals, ()
        for rival in rivals:
            assert super().add(rival) == Ok(None)
        result = super().add(product)
        if isinstance(result, Ok):
            self.added.append(product)
        return result


class RecordingIdentifyProduct:
    def __init__(self, products: RacingProducts) -> None:
        self._products = products
        self.runs: list[tuple[IdentifyProduct, int]] = []  # with how many products had been added by then

    def handle(self, request: IdentifyProduct) -> Result[ListingsIdentified, UnknownListings]:
        self.runs.append((request, len(self._products.added)))
        return Ok(ListingsIdentified(()))


class World:
    def __init__(self, *products: Product) -> None:
        self.products = RacingProducts()
        for product in products:
            assert self.products.add(product) == Ok(None)
        self.products.added.clear()
        self.watched = InMemoryWatchedProductRepository()
        self.identify = RecordingIdentifyProduct(self.products)
        self.clock = FakeClock(NOW)
        self.handler = ResolveProductsHandler(
            self.products,
            CodesProductMatcher(self.products),
            MonitoringProductWatch(self.watched),
            self.identify,
            self.clock,
        )

    def resolve(self, *lines: tuple[RequestedItem, ...]) -> tuple[ResolvedLine, ...]:
        result = self.handler.handle(ResolveProducts(lines))
        assert isinstance(result, Ok)
        assert len(result.value.lines) == len(lines)
        return result.value.lines

    def changed_nothing(self) -> bool:
        return (self.products.added, self.watched.list_all(), self.identify.runs) == ([], (), [])


def accepted(*products: Product, ignored: tuple[str, ...] = ()) -> ResolvedLine:
    """A line of products that all existed before."""
    return ResolvedLine(tuple(product.product_id.value for product in products), ignored_codes=ignored)


# Known products


@pytest.mark.parametrize(
    "item",
    [
        RequestedItem(ean="730143314442"),
        RequestedItem(ean="0 730143-314442"),
        RequestedItem(brand="amd", mpn="1001"),
        RequestedItem(ean=EAN_1, brand="AMD", mpn="100-1"),
        RequestedItem(ean=EAN_1, brand="Intel", model="Core i5"),  # the code decides, the model does not
    ],
)
def test_a_code_finds_its_product_which_becomes_watched(item: RequestedItem) -> None:
    world = World(RYZEN, CORE)

    assert world.resolve((item,)) == (accepted(RYZEN),)

    assert world.watched.list_all() == (WatchedProduct(RYZEN.product_id.value, NOW),)
    assert (world.products.added, world.identify.runs) == ([], [])


def test_an_unknown_ean_does_not_block_the_mpn_and_is_not_learned() -> None:
    world = World(RYZEN)

    assert world.resolve((RequestedItem(ean=NEW_EAN, brand="AMD", mpn="100-1", model="New name"),)) == (
        accepted(RYZEN),
    )

    assert world.products.find_by_gtin(Gtin.parse(NEW_EAN) or pytest.fail("a valid EAN")) is None
    assert world.products.get(RYZEN.product_id) == RYZEN


def test_the_products_keep_the_order_of_the_items_each_once() -> None:
    world = World(RYZEN, CORE)
    by_ean, by_mpn = RequestedItem(ean=EAN_2), RequestedItem(brand="Intel", mpn="BX-2")

    assert world.resolve((by_ean, RequestedItem(ean=EAN_1), by_mpn)) == (accepted(CORE, RYZEN),)


def test_watching_again_keeps_the_first_date() -> None:
    world = World(RYZEN)
    world.resolve((RequestedItem(ean=EAN_1),))
    world.clock.advance(timedelta(days=1))

    world.resolve((RequestedItem(ean=EAN_1),))

    assert world.watched.list_all() == (WatchedProduct(RYZEN.product_id.value, NOW),)


@pytest.mark.parametrize("ean", [INVALID_EAN, "12345", None])
def test_without_a_usable_code_the_brand_and_model_find_the_only_product_with_them(ean: str | None) -> None:
    world = World(RYZEN, CORE)

    [line] = world.resolve((RequestedItem(ean=ean, brand="INTEL", model="core-i5"),))

    assert line == accepted(CORE, ignored=() if ean is None else (ean,))


def test_a_brand_and_model_that_are_not_equal_create_a_product_even_when_close() -> None:
    world = World(CORE)

    [line] = world.resolve((RequestedItem(brand="Intel", model="Core i5 12400"),))

    [product] = world.products.added
    assert (product.name, line.created_product_ids, line.product_ids) == (
        "Intel Core i5 12400",
        (product.product_id.value,),
        (product.product_id.value,),
    )
    assert world.products.get(CORE.product_id) == CORE
    assert world.watched.list_all() == (WatchedProduct(product.product_id.value, NOW),)


# Codes that cannot be used


@pytest.mark.parametrize(
    ("item", "ignored"),
    [
        (RequestedItem(ean=INVALID_EAN, brand="AMD", mpn="100-1"), (INVALID_EAN,)),
        (RequestedItem(ean=" 123 ", brand="AMD", mpn="100-1"), ("123",)),
        (RequestedItem(ean=EAN_1, mpn="100-1"), ("100-1",)),
        (RequestedItem(ean=EAN_1, mpn=" ", brand=" "), ()),
        (RequestedItem(ean="", brand="AMD", mpn="100-1"), ()),
    ],
)
def test_a_code_that_cannot_be_used_is_ignored_and_reported(item: RequestedItem, ignored: tuple[str, ...]) -> None:
    assert World(RYZEN).resolve((item,)) == (accepted(RYZEN, ignored=ignored),)


def test_the_ignored_codes_of_every_item_are_reported_once() -> None:
    items = (RequestedItem(ean="1", brand="AMD", mpn="100-1"), RequestedItem(EAN_2, "X"), RequestedItem(EAN_1, "1"))

    assert World(RYZEN, CORE).resolve(items) == (accepted(RYZEN, CORE, ignored=("1", "X")),)


# Unknown products


def test_an_unknown_code_creates_a_watched_product_with_everything_that_is_usable() -> None:
    world = World(RYZEN)

    [line] = world.resolve((RequestedItem(NEW_EAN, "MPN-1", "Galax", "RTX 4070"),))

    [product] = world.products.added
    assert (product.name, product.identifiers) == (
        "Galax RTX 4070",
        ProductIdentifiers.from_texts((NEW_EAN,), "Galax", "RTX 4070", "MPN-1"),
    )
    assert line == ResolvedLine((product.product_id.value,), (product.product_id.value,))
    assert world.watched.list_all() == (WatchedProduct(product.product_id.value, NOW),)
    assert world.identify.runs == [(IdentifyProduct(), 1)]


def test_an_unknown_ean_creates_a_product_even_when_another_has_the_same_model() -> None:
    world = World(CORE)

    [line] = world.resolve((RequestedItem(NEW_EAN, brand="Intel", model="Core i5"),))

    assert line.created_product_ids == line.product_ids == (world.products.added[0].product_id.value,)


def test_a_model_without_a_usable_code_creates_a_product_without_one() -> None:
    world = World()

    [line] = world.resolve((RequestedItem(ean=INVALID_EAN, brand="Galax", model="RTX 4070"),))

    [product] = world.products.added
    assert product.identifiers == ProductIdentifiers.from_texts((), "Galax", "RTX 4070")
    assert (line.created_product_ids, line.ignored_codes) == ((product.product_id.value,), (INVALID_EAN,))


@pytest.mark.parametrize(
    "item", [RequestedItem(ean=NEW_EAN), RequestedItem(brand="Galax", model="RTX"), RequestedItem(None, "1", "Galax")]
)
def test_the_same_unknown_item_in_two_lines_creates_one_product(item: RequestedItem) -> None:
    world = World()

    first, second = world.resolve((item,), (item,))

    [product] = world.products.added
    assert first == ResolvedLine((product.product_id.value,), (product.product_id.value,))
    assert second == accepted(product)
    assert world.identify.runs == [(IdentifyProduct(), 1)]


def test_the_same_model_requested_later_finds_the_product() -> None:
    world, item = World(), RequestedItem(brand="Galax", model="RTX")
    world.resolve((item,))

    assert world.resolve((item,)) == (accepted(*world.products.added),)
    assert len(world.identify.runs) == 1


def test_items_of_one_line_that_share_an_unknown_code_are_one_product() -> None:
    world = World()

    [line] = world.resolve((RequestedItem(NEW_EAN, brand="Galax", model="RTX"), RequestedItem(ean=NEW_EAN)))

    [product] = world.products.added
    assert line == ResolvedLine((product.product_id.value,), (product.product_id.value,))


def test_listings_are_identified_once_after_every_line() -> None:
    world = World(RYZEN)

    world.resolve((RequestedItem(ean=NEW_EAN),), (RequestedItem(ean=OTHER_NEW_EAN),), (RequestedItem(ean=EAN_1),))

    assert world.identify.runs == [(IdentifyProduct(), 2)]


# Rejected lines


def test_a_conflict_rejects_only_its_line_and_names_both_products() -> None:
    world = World(RYZEN, CORE)

    conflict, other = world.resolve((RequestedItem(EAN_1, "BX-2", "Intel"),), (RequestedItem(ean=EAN_2),))

    assert (conflict.rejection, conflict.product_ids, conflict.created_product_ids) == ("identifier_conflict", (), ())
    assert conflict.detail is not None
    for product in (RYZEN, CORE):
        assert product.name in conflict.detail
        assert str(product.product_id.value) in conflict.detail
    assert other == accepted(CORE)
    assert world.watched.list_all() == (WatchedProduct(CORE.product_id.value, NOW),)


def test_a_model_of_several_products_rejects_the_line_and_names_them() -> None:
    twins = [a_product(name, brand="Asus", model="Dual") for name in ("Twin A", "Twin B")]
    world = World(*twins)

    [line] = world.resolve((RequestedItem(brand="asus", model="DUAL"),))

    assert (line.rejection, line.product_ids) == ("ambiguous_model", ())
    assert line.detail is not None
    assert all(twin.name in line.detail for twin in twins)
    assert world.changed_nothing()


@pytest.mark.parametrize(
    ("item", "ignored"),
    [
        (RequestedItem(), ()),
        (RequestedItem(brand="AMD"), ()),
        (RequestedItem(model="Ryzen"), ()),
        (RequestedItem(ean=INVALID_EAN), (INVALID_EAN,)),
        (RequestedItem(mpn="100-1", model="Ryzen"), ("100-1",)),
        (RequestedItem(brand="--", model="Ryzen", mpn="100-1"), ("100-1",)),
    ],
)
def test_an_item_with_nothing_usable_rejects_the_line(item: RequestedItem, ignored: tuple[str, ...]) -> None:
    world = World(RYZEN)

    [line] = world.resolve((item,))

    assert (line.rejection, line.ignored_codes) == ("no_usable_identifier", ignored)
    assert world.changed_nothing()


@pytest.mark.parametrize("main", [RequestedItem(ean=NEW_EAN), RequestedItem(ean=EAN_1)])
@pytest.mark.parametrize("bad", [RequestedItem(EAN_1, "BX-2", "Intel"), RequestedItem(brand="AMD")])
def test_one_bad_alternative_rejects_the_line_which_creates_and_watches_nothing(
    main: RequestedItem, bad: RequestedItem
) -> None:
    world = World(RYZEN, CORE)

    [line] = world.resolve((main, bad))

    assert line.rejection is not None
    assert (line.product_ids, line.created_product_ids) == ((), ())
    assert line.detail is not None
    assert "2" in line.detail
    assert world.changed_nothing()


def test_a_product_created_for_an_item_that_makes_a_later_one_conflict_stays_unwatched() -> None:
    world = World(RYZEN)

    [line] = world.resolve((RequestedItem(None, "GPU-1", "Galax"), RequestedItem(EAN_1, "GPU-1", "Galax")))

    [product] = world.products.added
    assert (line.rejection, line.product_ids) == ("identifier_conflict", ())
    assert line.created_product_ids == (product.product_id.value,)
    assert world.watched.list_all() == ()
    assert len(world.identify.runs) == 1


# Another thread adds the same code


def test_a_code_taken_meanwhile_is_matched_again() -> None:
    world, rival = World(), a_product("Rival", NEW_EAN)
    world.products.rivals = (rival,)

    assert world.resolve((RequestedItem(ean=NEW_EAN, brand="Galax", model="RTX"),)) == (accepted(rival),)

    assert world.watched.list_all() == (WatchedProduct(rival.product_id.value, NOW),)
    assert (world.products.added, world.identify.runs) == ([], [])


def test_codes_taken_meanwhile_by_two_products_reject_the_line() -> None:
    world = World()
    world.products.rivals = (a_product("A", NEW_EAN), a_product("B", brand="Galax", mpn="GPU-1"))

    [line] = world.resolve((RequestedItem(NEW_EAN, "GPU-1", "Galax"),))

    assert (line.rejection, line.created_product_ids) == ("identifier_conflict", ())
    assert world.changed_nothing()


def test_a_refused_product_whose_code_nobody_has_is_a_bug() -> None:
    class RefusingProducts(RacingProducts):
        def add(self, product: Product) -> Result[None, CodeAlreadyTaken]:
            mpn = product.identifiers.mpn
            assert isinstance(mpn, BrandedMpn)
            return Err(CodeAlreadyTaken(mpn, ProductId.new()))

    products = RefusingProducts()
    watch = MonitoringProductWatch(InMemoryWatchedProductRepository())
    identify = RecordingIdentifyProduct(products)
    handler = ResolveProductsHandler(products, CodesProductMatcher(products), watch, identify, FakeClock(NOW))

    with pytest.raises(RuntimeError, match="no product matches"):
        handler.handle(ResolveProducts(((RequestedItem(None, "GPU-1", "Galax"),),)))
