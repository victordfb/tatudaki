from typing import Never
from uuid import uuid7

import pytest

from cava.core.identification.application.commands.resolve_products import RequestedItem
from cava.core.identification.application.queries.find_products import (
    FindProducts,
    FoundLine,
    FoundProduct,
    ProductsFound,
)
from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers
from cava.core.planning.application.ports.product_lookup import LookedUpLine, LookedUpProduct
from cava.core.planning.domain.shopping_list import LineRejection
from cava.core.planning.infrastructure.identified_product_lookup import IdentifiedProductLookup
from cava.core.shared_kernel.result import Ok, Result

ONE, TWO = uuid7(), uuid7()


class StubFindProducts:
    def __init__(self, *lines: FoundLine) -> None:
        self._lines = lines
        self.received: list[FindProducts] = []

    def handle(self, request: FindProducts) -> Result[ProductsFound, Never]:
        self.received.append(request)
        return Ok(ProductsFound(self._lines))


def test_requests_and_answers_are_translated_field_by_field() -> None:
    stub = StubFindProducts(
        FoundLine((FoundProduct(ONE, "One"), FoundProduct(TWO, "Two"))),
        FoundLine(rejection="ambiguous_model", detail="two products"),
        FoundLine(),
    )
    items = (ItemIdentifiers("ean", "mpn", "brand", "model"), ItemIdentifiers(ean="other"))

    found = IdentifiedProductLookup(stub).find((items, (ItemIdentifiers(),), ()))

    assert stub.received == [
        FindProducts(
            (
                (RequestedItem("ean", "mpn", "brand", "model"), RequestedItem(ean="other")),
                (RequestedItem(),),
                (),
            )
        )
    ]
    assert found == (
        LookedUpLine((LookedUpProduct(str(ONE), "One"), LookedUpProduct(str(TWO), "Two"))),
        LookedUpLine(rejection=LineRejection.AMBIGUOUS_MODEL, rejection_detail="two products"),
        LookedUpLine(),
    )


def test_every_rejection_has_a_planning_counterpart() -> None:
    stub = StubFindProducts(
        FoundLine(rejection="identifier_conflict"),
        FoundLine(rejection="no_usable_identifier"),
        FoundLine(rejection="ambiguous_model"),
    )

    found = IdentifiedProductLookup(stub).find(((), (), ()))

    assert [line.rejection for line in found] == list(LineRejection)


def test_no_lines_make_an_empty_answer() -> None:
    assert IdentifiedProductLookup(StubFindProducts()).find(()) == ()


@pytest.mark.parametrize("count", [1, 3])
def test_one_answer_per_line(count: int) -> None:
    stub = StubFindProducts(*[FoundLine()] * count)

    assert len(IdentifiedProductLookup(stub).find(tuple(() for _ in range(count)))) == count
