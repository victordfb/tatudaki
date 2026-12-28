from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from cava.core.identification.application.commands.identify_product import ListingsIdentified, UnknownListings
from cava.core.identification.application.commands.resolve_products import RequestedItem, ResolveProducts
from cava.core.identification.application.handlers.resolve_products_handler import ResolveProductsHandler
from cava.core.identification.domain.product_identifiers import ProductIdentifiers
from cava.core.identification.infrastructure.codes_product_matcher import CodesProductMatcher
from cava.core.identification.infrastructure.in_memory import InMemoryProductRepository
from cava.core.identification.infrastructure.monitoring_product_watch import MonitoringProductWatch
from cava.core.monitoring.infrastructure.in_memory import InMemoryWatchedProductRepository
from cava.core.planning.application.commands.create_buy_plan import ShoppingListLine
from cava.core.planning.infrastructure.csv_shopping_list_reader import CsvShoppingListReader
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Ok, Result

LIST_FILE = Path(__file__).resolve().parents[2] / "validation" / "validation-list.csv"
HEADER = "qty;EAN;MPN;brand;model;alternatives;used_allowed"


def the_lines() -> tuple[ShoppingListLine, ...]:
    result = CsvShoppingListReader().read(LIST_FILE.read_bytes())
    assert isinstance(result, Ok), result
    return result.value.lines


def identifiers_of(line: ShoppingListLine) -> ProductIdentifiers:
    [item] = line.accepted_items
    return ProductIdentifiers.from_texts(
        gtins=() if item.ean is None else (item.ean,), brand=item.brand, model=item.model, mpn=item.mpn
    )


def test_the_file_has_the_header_first_and_is_utf8_without_a_byte_order_mark() -> None:
    raw = LIST_FILE.read_bytes()

    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8").splitlines()[0] == HEADER


def test_the_file_reads_without_a_problem_into_fifty_lines() -> None:
    assert len(the_lines()) == 50


def test_the_file_has_fifty_data_rows_and_a_header() -> None:
    rows = [row for row in LIST_FILE.read_text(encoding="utf-8").splitlines() if row.strip()]

    assert len(rows) == 51


def test_every_line_is_one_new_unit_of_one_item() -> None:
    for line in the_lines():
        assert line.quantity == 1
        assert line.used_allowed is False
        assert len(line.accepted_items) == 1
        assert line.accepted_products == ()


def test_every_line_has_a_usable_identification_path_and_a_label() -> None:
    for line in the_lines():
        identifiers = identifiers_of(line)
        assert identifiers.has_code or identifiers.model is not None, line.label
        [item] = line.accepted_items
        assert (item.brand or "").strip(), line.label
        assert (item.model or "").strip(), line.label
        assert line.label.strip() == f"{item.brand} {item.model}"


def test_the_three_identification_paths_are_all_exercised() -> None:
    items = [line.accepted_items[0] for line in the_lines()]
    with_ean = [item for item in items if item.ean]
    with_mpn = [item for item in items if not item.ean and item.mpn]
    only_text = [item for item in items if not item.ean and not item.mpn]

    assert len(with_ean) >= 25
    assert len(with_mpn) >= 12
    assert len(only_text) >= 5
    assert len(with_ean) + len(with_mpn) + len(only_text) == 50


def test_every_ean_is_a_valid_gtin_with_a_correct_check_digit() -> None:
    for line in the_lines():
        [item] = line.accepted_items
        if item.ean is None:
            continue
        identifiers = ProductIdentifiers.from_texts(gtins=(item.ean,), brand=item.brand, model=item.model)
        assert len(identifiers.gtins) == 1, f"{item.ean} is not a valid EAN ({line.label})"
        [gtin] = identifiers.gtins
        assert len(item.ean) == 13, item.ean
        assert item.ean.isdigit(), item.ean
        assert gtin.value == item.ean.zfill(14)  # Gtin keeps the 14-digit form


def test_no_ean_mpn_or_brand_and_model_repeats() -> None:
    items = [line.accepted_items[0] for line in the_lines()]
    eans = Counter(item.ean for item in items if item.ean)
    mpns = Counter((item.brand.casefold(), item.mpn.casefold()) for item in items if item.brand and item.mpn)
    models = Counter((item.brand.casefold(), item.model.casefold()) for item in items if item.brand and item.model)

    assert [code for code, count in eans.items() if count > 1] == []
    assert [pair for pair, count in mpns.items() if count > 1] == []
    assert [pair for pair, count in models.items() if count > 1] == []


class NothingToIdentify:
    def handle(self, request: object) -> Result[ListingsIdentified, UnknownListings]:
        return Ok(ListingsIdentified(()))


def test_a_real_resolution_creates_fifty_distinct_products_and_rejects_none() -> None:
    products = InMemoryProductRepository()
    handler = ResolveProductsHandler(
        products,
        CodesProductMatcher(products),
        MonitoringProductWatch(InMemoryWatchedProductRepository()),
        NothingToIdentify(),
        FakeClock(datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)),
    )
    requested = tuple(
        tuple(RequestedItem(item.ean, item.mpn, item.brand, item.model) for item in line.accepted_items)
        for line in the_lines()
    )

    result = handler.handle(ResolveProducts(requested))

    assert isinstance(result, Ok)
    assert [line.rejection for line in result.value.lines] == [None] * 50
    created = {product_id for line in result.value.lines for product_id in line.created_product_ids}
    assert len(created) == 50
    assert all(len(line.product_ids) == 1 for line in result.value.lines)
    assert len(products.all()) == 50


@pytest.mark.parametrize("variant", ["bytes", "text"])
def test_the_file_reads_the_same_as_bytes_and_as_text(variant: str) -> None:
    content: str | bytes = LIST_FILE.read_bytes() if variant == "bytes" else LIST_FILE.read_text(encoding="utf-8")

    result = CsvShoppingListReader().read(content)

    assert isinstance(result, Ok)
    assert result.value.lines == the_lines()
