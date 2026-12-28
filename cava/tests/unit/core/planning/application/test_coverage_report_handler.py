from collections.abc import Mapping
from datetime import datetime, timedelta
from uuid import UUID, uuid7

import pytest

from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers
from cava.core.planning.application.handlers.coverage_report_handler import CoverageReportHandler
from cava.core.planning.application.ports.product_lookup import LookedUpLine, LookedUpProduct
from cava.core.planning.application.queries.coverage_report import (
    CoverageLineView,
    CoverageReport,
    CoverageReportView,
    SourceCoverageView,
)
from cava.core.planning.application.queries.read_shopping_list import UnreadableShoppingList
from cava.core.planning.domain.offer import Offer, OfferId
from cava.core.planning.domain.shopping_list import LineRejection
from cava.core.planning.domain.source_shipping import QuotedShipping
from cava.core.planning.domain.values import Condition, OrderGroup, PaymentMethod, ProductId
from cava.core.planning.infrastructure.csv_shopping_list_reader import CsvShoppingListReader
from cava.core.planning.infrastructure.in_memory import InMemoryOfferCatalog
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
SOURCES = ("Kabum", "Pichau", "Terabyte", "Mercado Livre")
HEADER = "qty;EAN;MPN;brand;model;alternatives;used_allowed\n"
ONE, TWO, THREE = uuid7(), uuid7(), uuid7()
LIST_3 = HEADER + "1;;;AMD;One;;\n1;;;AMD;Two;;\n1;;;AMD;Three;;\n"


class ScriptedLookup:
    def __init__(self, *answers: LookedUpLine) -> None:
        self._answers = answers
        self.received: list[tuple[tuple[ItemIdentifiers, ...], ...]] = []

    def find(self, lines: tuple[tuple[ItemIdentifiers, ...], ...]) -> tuple[LookedUpLine, ...]:
        self.received.append(lines)
        assert len(lines) == len(self._answers)
        return self._answers


class RecordingCatalog(InMemoryOfferCatalog):
    def __init__(self, offers: list[Offer], failing: tuple[str, ...] = (), awaiting: dict[str, int] | None = None):
        super().__init__(offers, (), (), failing)
        self.calls: list[str] = []
        self._awaiting = awaiting or {}  # product id -> one listing awaiting review

    def offers_for(
        self, product_ids: frozenset[ProductId], quotes: Mapping[OrderGroup, QuotedShipping] | None = None
    ) -> tuple[Offer, ...]:
        self.calls.append("offers")
        return super().offers_for(product_ids, quotes)

    def failing_sources_for(self, sources: frozenset[str]) -> frozenset[str]:
        self.calls.append("failing")
        self.last_sources = sources
        return super().failing_sources_for(sources)

    def listings_awaiting_review_for(self, product_ids: frozenset[ProductId]) -> int:
        self.calls.append("review")
        return sum(1 for key in self._awaiting if ProductId(key) in product_ids)


class Names:
    def __init__(self, *names: str) -> None:
        self._names = names

    def names(self) -> tuple[str, ...]:
        return self._names


def the_product(product_id: UUID, name: str = "Part") -> LookedUpProduct:
    return LookedUpProduct(str(product_id), name)


def an_offer(product_id: UUID, source: str, *, seen_at: datetime = NOW, condition: Condition = Condition.NEW) -> Offer:
    return Offer(
        OfferId(f"{source}-{product_id}-{condition}-{seen_at.isoformat()}"),
        ProductId(str(product_id)),
        OrderGroup(source),
        condition,
        {PaymentMethod.CARD: Money.of("10.00")},  # type: ignore[arg-type]
        None,
        None,
        seen_at,
        None,
    )


def a_handler(
    lookup: ScriptedLookup,
    catalog: RecordingCatalog,
    sources: tuple[str, ...] = SOURCES,
    clock: FakeClock | None = None,
) -> CoverageReportHandler:
    return CoverageReportHandler(CsvShoppingListReader(), lookup, catalog, Names(*sources), clock or FakeClock(NOW))


def report(handler: CoverageReportHandler, content: str | bytes = LIST_3) -> CoverageReportView:
    result = handler.handle(CoverageReport(content))
    assert isinstance(result, Ok), result
    return result.value


def three_found() -> ScriptedLookup:
    return ScriptedLookup(
        LookedUpLine((the_product(ONE),)), LookedUpLine((the_product(TWO),)), LookedUpLine((the_product(THREE),))
    )


def test_each_line_shows_its_sources_in_registration_order_and_the_summary() -> None:
    catalog = RecordingCatalog([an_offer(ONE, "Kabum"), an_offer(TWO, "Pichau"), an_offer(TWO, "Kabum")])

    view = report(a_handler(three_found(), catalog))

    assert [line.sources for line in view.lines] == [("Kabum",), ("Kabum", "Pichau"), ()]
    assert view.summary == "2/3 found on 4 sources"
    assert (view.found, view.total) == (2, 3)
    assert view.checked_at == NOW


def test_line_numbers_are_one_based_and_labels_come_from_the_list() -> None:
    view = report(a_handler(three_found(), RecordingCatalog([])))

    assert [(line.line_number, line.label) for line in view.lines] == [(1, "AMD One"), (2, "AMD Two"), (3, "AMD Three")]


def test_the_products_of_a_line_are_reported_with_their_names() -> None:
    lookup = ScriptedLookup(LookedUpLine((the_product(ONE, "Ryzen"),)), LookedUpLine(), LookedUpLine())

    view = report(a_handler(lookup, RecordingCatalog([])))

    [product] = view.lines[0].products
    assert (product.product_id, product.name) == (ONE, "Ryzen")


def test_by_source_lists_every_registered_source_in_order_with_zeros() -> None:
    catalog = RecordingCatalog([an_offer(ONE, "Pichau"), an_offer(TWO, "Pichau"), an_offer(TWO, "Terabyte")])

    view = report(a_handler(three_found(), catalog))

    assert view.by_source == (
        SourceCoverageView("Kabum", 0),
        SourceCoverageView("Pichau", 2),
        SourceCoverageView("Terabyte", 1),
        SourceCoverageView("Mercado Livre", 0),
    )


def test_nothing_found_reads_zero_of_the_total() -> None:
    view = report(a_handler(three_found(), RecordingCatalog([])))

    assert view.summary == "0/3 found on 4 sources"


def test_one_registered_source_is_singular() -> None:
    view = report(a_handler(three_found(), RecordingCatalog([an_offer(ONE, "Kabum")]), sources=("Kabum",)))

    assert view.summary == "1/3 found on 1 source"
    assert view.by_source == (SourceCoverageView("Kabum", 1),)


def test_a_stale_offer_does_not_count_but_one_seen_exactly_24_hours_ago_does() -> None:
    catalog = RecordingCatalog(
        [
            an_offer(ONE, "Kabum", seen_at=NOW - timedelta(hours=24)),
            an_offer(TWO, "Kabum", seen_at=NOW - timedelta(hours=24, seconds=1)),
        ]
    )

    view = report(a_handler(three_found(), catalog))

    assert [line.sources for line in view.lines] == [("Kabum",), (), ()]


def test_the_clock_decides_freshness() -> None:
    catalog = RecordingCatalog([an_offer(ONE, "Kabum")])
    clock = FakeClock(NOW)
    handler = a_handler(three_found(), catalog, clock=clock)
    assert report(handler).lines[0].sources == ("Kabum",)

    clock.advance(timedelta(hours=25))

    assert report(handler).lines[0].sources == ()


def test_a_failing_source_does_not_count() -> None:
    catalog = RecordingCatalog([an_offer(ONE, "Kabum"), an_offer(ONE, "Pichau")], failing=("Kabum",))

    view = report(a_handler(three_found(), catalog))

    assert view.lines[0].sources == ("Pichau",)
    assert catalog.last_sources == frozenset(SOURCES)


def test_a_used_offer_counts_only_for_a_line_that_allows_used() -> None:
    content = HEADER + "1;;;AMD;One;;sim\n1;;;AMD;Two;;\n1;;;AMD;Three;;\n"
    catalog = RecordingCatalog(
        [an_offer(ONE, "Kabum", condition=Condition.USED), an_offer(TWO, "Kabum", condition=Condition.USED)]
    )

    view = report(a_handler(three_found(), catalog), content)

    assert [line.sources for line in view.lines] == [("Kabum",), (), ()]


def test_a_line_with_alternatives_is_covered_by_any_of_its_products() -> None:
    content = HEADER + "1;;;AMD;One;;\n"
    lookup = ScriptedLookup(LookedUpLine((the_product(ONE), the_product(TWO))))
    catalog = RecordingCatalog([an_offer(ONE, "Kabum"), an_offer(TWO, "Terabyte")])

    view = report(a_handler(lookup, catalog), content)

    assert view.lines[0].sources == ("Kabum", "Terabyte")
    assert len(view.lines[0].products) == 2


@pytest.mark.parametrize(
    ("looked_up", "problem", "detail"),
    [
        (LookedUpLine(), "no_products", None),
        (
            LookedUpLine(rejection=LineRejection.IDENTIFIER_CONFLICT, rejection_detail="item 1: x"),
            "identifier_conflict",
            "item 1: x",
        ),
        (LookedUpLine(rejection=LineRejection.NO_USABLE_IDENTIFIER, rejection_detail="y"), "no_usable_identifier", "y"),
        (LookedUpLine(rejection=LineRejection.AMBIGUOUS_MODEL, rejection_detail="z"), "ambiguous_model", "z"),
    ],
)
def test_a_line_without_products_gives_its_problem(looked_up: LookedUpLine, problem: str, detail: str | None) -> None:
    lookup = ScriptedLookup(looked_up, LookedUpLine(), LookedUpLine())

    view = report(a_handler(lookup, RecordingCatalog([an_offer(ONE, "Kabum")])))

    first = view.lines[0]
    assert (first.problem, first.detail, first.products, first.sources, first.found) == (problem, detail, (), (), False)


def test_a_line_with_a_problem_counts_in_the_total_but_not_in_found() -> None:
    lookup = ScriptedLookup(LookedUpLine(), LookedUpLine((the_product(TWO),)), LookedUpLine())

    view = report(a_handler(lookup, RecordingCatalog([an_offer(TWO, "Kabum")])))

    assert view.summary == "1/3 found on 4 sources"
    assert [line.problem for line in view.lines] == ["no_products", None, "no_products"]


def test_a_found_line_without_a_fresh_offer_has_no_problem() -> None:
    view = report(a_handler(three_found(), RecordingCatalog([])))

    assert [line.problem for line in view.lines] == [None, None, None]


def test_the_database_is_not_asked_for_offers_or_review_when_no_product_is_found() -> None:
    lookup = ScriptedLookup(LookedUpLine(), LookedUpLine(), LookedUpLine())
    catalog = RecordingCatalog([an_offer(ONE, "Kabum")])

    view = report(a_handler(lookup, catalog))

    assert catalog.calls == ["failing"]
    assert (view.review_backlog, [line.awaiting_review for line in view.lines]) == (0, [0, 0, 0])
    assert view.summary == "0/3 found on 4 sources"


def test_offers_are_read_once_over_all_the_products() -> None:
    catalog = RecordingCatalog([])

    report(a_handler(three_found(), catalog))

    assert catalog.calls.count("offers") == 1


def test_the_review_backlog_is_counted_per_line_and_once_over_all_products() -> None:
    lookup = ScriptedLookup(LookedUpLine((the_product(ONE),)), LookedUpLine((the_product(ONE),)), LookedUpLine())
    catalog = RecordingCatalog([], awaiting={str(ONE): 1})

    view = report(a_handler(lookup, catalog))

    assert [line.awaiting_review for line in view.lines] == [1, 1, 0]
    assert view.review_backlog == 1


def test_a_malformed_list_is_unreadable_and_nothing_is_read_from_the_data() -> None:
    lookup = ScriptedLookup()
    catalog = RecordingCatalog([])

    result = a_handler(lookup, catalog).handle(CoverageReport("qty;EAN\n"))

    assert isinstance(result, Err)
    assert isinstance(result.error, UnreadableShoppingList)
    assert result.error.problems
    assert lookup.received == []
    assert catalog.calls == []


def test_the_problems_are_those_of_the_shopping_list_reader() -> None:
    content = HEADER + "0;;;AMD;One;;\nx;;;AMD;Two;;\n"

    expected = CsvShoppingListReader().read(content)
    result = a_handler(ScriptedLookup(), RecordingCatalog([])).handle(CoverageReport(content))

    assert isinstance(expected, Err)
    assert result == Err(expected.error)
    assert len(expected.error.problems) == 2


@pytest.mark.parametrize("content", ["", "   \n", b"\xff\xfe\x00\x81"])
def test_a_blank_or_unreadable_content_is_an_error(content: str | bytes) -> None:
    result = a_handler(ScriptedLookup(), RecordingCatalog([])).handle(CoverageReport(content))

    assert isinstance(result, Err)


def test_the_bytes_of_a_file_are_read_like_text() -> None:
    view = report(a_handler(three_found(), RecordingCatalog([an_offer(ONE, "Kabum")])), LIST_3.encode("utf-8"))

    assert view.summary == "1/3 found on 4 sources"


def test_the_lookup_receives_the_accepted_items_of_each_line() -> None:
    lookup = three_found()

    report(a_handler(lookup, RecordingCatalog([])))

    [lines] = lookup.received
    assert [items[0].brand for items in lines] == ["AMD", "AMD", "AMD"]
    assert [items[0].model for items in lines] == ["One", "Two", "Three"]


def test_running_twice_gives_the_same_report() -> None:
    handler = a_handler(three_found(), RecordingCatalog([an_offer(ONE, "Kabum")]))

    assert report(handler) == report(handler)


def test_the_found_property_of_a_line_follows_its_sources() -> None:
    assert CoverageLineView(1, "x", (), ("Kabum",), 0).found is True
    assert CoverageLineView(1, "x", (), (), 0).found is False
