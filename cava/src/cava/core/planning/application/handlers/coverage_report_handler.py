from datetime import datetime
from typing import assert_never
from uuid import UUID

from cava.core.planning.application.commands.create_buy_plan import ShoppingListLine
from cava.core.planning.application.ports.coverage_sources import CoverageSources
from cava.core.planning.application.ports.offer_catalog import OfferCatalog
from cava.core.planning.application.ports.product_lookup import LookedUpLine, ProductLookup
from cava.core.planning.application.ports.shopping_list_reader import ShoppingListReader
from cava.core.planning.application.queries.coverage_report import (
    CoverageLineView,
    CoverageProblem,
    CoverageProductView,
    CoverageReport,
    CoverageReportView,
    SourceCoverageView,
)
from cava.core.planning.application.queries.read_shopping_list import UnreadableShoppingList
from cava.core.planning.domain.coverage import sources_with_fresh_offer
from cava.core.planning.domain.offer import Offer
from cava.core.planning.domain.shopping_list import LineRejection
from cava.core.planning.domain.values import ProductId
from cava.core.shared_kernel.clock import Clock
from cava.core.shared_kernel.result import Err, Ok, Result


class CoverageReportHandler:
    def __init__(
        self,
        reader: ShoppingListReader,
        product_lookup: ProductLookup,
        offer_catalog: OfferCatalog,
        sources: CoverageSources,
        clock: Clock,
    ) -> None:
        self._reader = reader
        self._product_lookup = product_lookup
        self._offer_catalog = offer_catalog
        self._sources = sources
        self._clock = clock

    def handle(self, request: CoverageReport) -> Result[CoverageReportView, UnreadableShoppingList]:
        match self._reader.read(request.content):
            case Err(unreadable):
                return Err(unreadable)
            case Ok(read):
                lines = read.lines
        now = self._clock.now()
        registered = self._sources.names()
        looked_up = self._product_lookup.find(tuple(line.accepted_items for line in lines))
        all_products = frozenset(ProductId(product.product_id) for found in looked_up for product in found.products)
        offers = self._offer_catalog.offers_for(all_products) if all_products else ()
        failing = self._offer_catalog.failing_sources_for(frozenset(registered))
        views = tuple(
            self._line_view(number, line, found, offers, failing, now, registered)
            for number, (line, found) in enumerate(zip(lines, looked_up, strict=True), start=1)
        )
        by_source = tuple(
            SourceCoverageView(source, sum(source in view.sources for view in views)) for source in registered
        )
        backlog = self._offer_catalog.listings_awaiting_review_for(all_products) if all_products else 0
        return Ok(CoverageReportView(views, by_source, backlog, now))

    def _line_view(
        self,
        number: int,
        line: ShoppingListLine,
        found: LookedUpLine,
        offers: tuple[Offer, ...],
        failing: frozenset[str],
        now: datetime,
        registered: tuple[str, ...],
    ) -> CoverageLineView:
        products = frozenset(ProductId(product.product_id) for product in found.products)
        sources = sources_with_fresh_offer(offers, products, line.used_allowed, failing, now, registered)
        awaiting = self._offer_catalog.listings_awaiting_review_for(products) if products else 0
        return CoverageLineView(
            line_number=number,
            label=line.label,
            products=tuple(CoverageProductView(UUID(p.product_id), p.name) for p in found.products),
            sources=sources,
            awaiting_review=awaiting,
            problem=_problem_of(found),
            detail=found.rejection_detail,
        )


def _problem_of(found: LookedUpLine) -> CoverageProblem | None:
    match found.rejection:
        case None:
            return None if found.products else "no_products"
        case LineRejection.IDENTIFIER_CONFLICT:
            return "identifier_conflict"
        case LineRejection.NO_USABLE_IDENTIFIER:
            return "no_usable_identifier"
        case LineRejection.AMBIGUOUS_MODEL:
            return "ambiguous_model"
        case unexpected:
            assert_never(unexpected)
