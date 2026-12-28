from typing import Never
from uuid import uuid7

from cava.core.identification.application.commands.resolve_products import (
    ProductsResolved,
    RequestedItem,
    ResolvedLine,
    ResolveProducts,
)
from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers
from cava.core.planning.application.ports.product_resolver import LineProducts
from cava.core.planning.domain.shopping_list import LineRejection
from cava.core.planning.infrastructure.identified_product_resolver import IdentifiedProductResolver
from cava.core.shared_kernel.result import Ok, Result

ONE, TWO = uuid7(), uuid7()


class StubResolveProducts:
    def __init__(self, *lines: ResolvedLine) -> None:
        self._lines = lines
        self.received: list[ResolveProducts] = []

    def handle(self, request: ResolveProducts) -> Result[ProductsResolved, Never]:
        self.received.append(request)
        return Ok(ProductsResolved(self._lines))


def test_requests_and_answers_are_translated_field_by_field() -> None:
    stub = StubResolveProducts(
        ResolvedLine((ONE, TWO), (TWO,), ignored_codes=("9",)),
        ResolvedLine(rejection="ambiguous_model", detail="two products"),
    )
    items = (ItemIdentifiers("ean", "mpn", "brand", "model"), ItemIdentifiers(ean="other"))

    resolved = IdentifiedProductResolver(stub).resolve((items, (ItemIdentifiers(),)))

    assert stub.received == [
        ResolveProducts(
            ((RequestedItem("ean", "mpn", "brand", "model"), RequestedItem(ean="other")), (RequestedItem(),))
        )
    ]
    assert resolved == (
        LineProducts((str(ONE), str(TWO)), (str(TWO),), ignored_codes=("9",)),
        LineProducts(rejection=LineRejection.AMBIGUOUS_MODEL, rejection_detail="two products"),
    )


def test_every_rejection_has_a_planning_counterpart() -> None:
    stub = StubResolveProducts(
        ResolvedLine(rejection="identifier_conflict"),
        ResolvedLine(rejection="no_usable_identifier"),
        ResolvedLine(rejection="ambiguous_model"),
    )

    resolved = IdentifiedProductResolver(stub).resolve(((), (), ()))

    assert [line.rejection for line in resolved] == list(LineRejection)
