import pytest

from cava.core.identification.application.commands.resolve_products import RequestedItem
from cava.core.identification.application.handlers.find_products_handler import FindProductsHandler
from cava.core.identification.application.ports.product_repository import CodeAlreadyTaken
from cava.core.identification.application.queries.find_products import FindProducts, FoundLine, FoundProduct
from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.codes_product_matcher import CodesProductMatcher
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository
from cava.core.shared_kernel.result import Ok, Result

EAN_1, EAN_2, UNKNOWN_EAN = "0730143314442", "4006381333931", "4711081234562"


def a_product(
    name: str, *gtins: str, brand: str | None = None, model: str | None = None, mpn: str | None = None
) -> Product:
    return Product(ProductId.new(), name, ProductIdentifiers.from_texts(gtins, brand, model, mpn))


RYZEN = a_product("Ryzen", EAN_1, brand="AMD", mpn="100-1", model="Ryzen 5")
CORE = a_product("Core", EAN_2, brand="Intel", model="Core i5", mpn="BX-2")


class ReadOnlyProducts(InMemoryProductRepository):
    """Products that raise on every write once locked, as a read-only query must never write."""

    def __init__(self) -> None:
        super().__init__()
        self.locked = False

    def add(self, product: Product) -> Result[None, CodeAlreadyTaken]:
        assert not self.locked, "a write on a read-only query"
        return super().add(product)


def a_handler(*products: Product) -> tuple[FindProductsHandler, ReadOnlyProducts]:
    repository = ReadOnlyProducts()
    for product in products:
        assert repository.add(product) == Ok(None)
    repository.locked = True
    return FindProductsHandler(repository, CodesProductMatcher(repository)), repository


def find(handler: FindProductsHandler, *lines: tuple[RequestedItem, ...]) -> tuple[FoundLine, ...]:
    result = handler.handle(FindProducts(lines))
    assert isinstance(result, Ok)
    assert len(result.value.lines) == len(lines)
    return result.value.lines


def found(*products: Product) -> FoundLine:
    return FoundLine(tuple(FoundProduct(product.product_id.value, product.name) for product in products))


def test_no_lines_find_nothing() -> None:
    handler, _ = a_handler(RYZEN)

    assert find(handler) == ()


def test_a_known_ean_finds_its_product_with_its_name() -> None:
    handler, _ = a_handler(RYZEN, CORE)

    assert find(handler, (RequestedItem(ean=EAN_2),)) == (found(CORE),)


def test_a_known_brand_and_mpn_finds_its_product() -> None:
    handler, _ = a_handler(RYZEN, CORE)

    assert find(handler, (RequestedItem(brand="amd", mpn="1001"),)) == (found(RYZEN),)


def test_an_unknown_product_is_not_in_the_line_and_nothing_is_created() -> None:
    handler, repository = a_handler(RYZEN)
    before = repository.all()

    assert find(handler, (RequestedItem(ean=UNKNOWN_EAN, brand="Galax", model="RTX"),)) == (FoundLine(),)

    assert repository.all() == before


def test_a_line_with_a_known_and_an_unknown_item_has_only_the_known_one() -> None:
    handler, _ = a_handler(RYZEN)

    assert find(handler, (RequestedItem(ean=UNKNOWN_EAN), RequestedItem(ean=EAN_1))) == (found(RYZEN),)


def test_the_products_of_a_line_keep_the_order_of_the_items_each_once() -> None:
    handler, _ = a_handler(RYZEN, CORE)
    items = (RequestedItem(ean=EAN_2), RequestedItem(ean=EAN_1), RequestedItem(brand="Intel", mpn="BX-2"))

    assert find(handler, items) == (found(CORE, RYZEN),)


def test_one_answer_per_line_in_order() -> None:
    handler, _ = a_handler(RYZEN, CORE)

    lines = find(handler, (RequestedItem(ean=EAN_2),), (RequestedItem(ean=UNKNOWN_EAN),), (RequestedItem(ean=EAN_1),))

    assert lines == (found(CORE), FoundLine(), found(RYZEN))


def test_conflicting_codes_are_rejected_with_a_detail() -> None:
    handler, _ = a_handler(RYZEN, CORE)

    [line] = find(handler, (RequestedItem(ean=EAN_1, brand="Intel", mpn="BX-2"),))

    assert line.products == ()
    assert line.rejection == "identifier_conflict"
    assert line.detail is not None
    assert line.detail.startswith("item 1: EAN ")
    assert "Ryzen" in line.detail
    assert "Core" in line.detail


def test_an_item_without_a_usable_identifier_is_rejected() -> None:
    handler, _ = a_handler(RYZEN)

    [line] = find(handler, (RequestedItem(),))

    assert line == FoundLine(
        rejection="no_usable_identifier",
        detail="item 1: it needs a valid EAN, a brand with an MPN, or a brand with a model",
    )


def test_a_brand_and_model_of_several_products_is_ambiguous() -> None:
    first = a_product("First", brand="Alfa", model="Bravo")
    second = a_product("Second", brand="Alfa", model="Bravo")
    handler, _ = a_handler(first, second)

    [line] = find(handler, (RequestedItem(brand="Alfa", model="Bravo"),))

    assert line.products == ()
    assert line.rejection == "ambiguous_model"
    assert line.detail is not None
    assert line.detail.startswith("item 1: the brand and model belong to 2 products")


def test_the_rejected_item_is_numbered_by_its_position_in_the_line() -> None:
    handler, _ = a_handler(RYZEN)

    [line] = find(handler, (RequestedItem(ean=EAN_1), RequestedItem()))

    assert line.rejection == "no_usable_identifier"
    assert line.detail is not None
    assert line.detail.startswith("item 2:")


def test_a_rejected_line_does_not_stop_the_others() -> None:
    handler, _ = a_handler(RYZEN)

    lines = find(handler, (RequestedItem(),), (RequestedItem(ean=EAN_1),))

    assert [line.rejection for line in lines] == ["no_usable_identifier", None]
    assert lines[1] == found(RYZEN)


def test_a_lookup_writes_nothing() -> None:
    handler, repository = a_handler(RYZEN, CORE)
    before = repository.all()

    find(handler, (RequestedItem(ean=UNKNOWN_EAN),), (RequestedItem(ean=EAN_1),), (RequestedItem(),))

    assert repository.all() == before


def test_a_write_to_the_repository_would_be_caught_by_the_fake() -> None:
    _, repository = a_handler(RYZEN)

    with pytest.raises(AssertionError, match="read-only"):
        repository.add(CORE)


def test_the_handler_is_given_no_way_to_watch_or_identify() -> None:
    import inspect

    assert list(inspect.signature(FindProductsHandler).parameters) == ["products", "matcher"]
