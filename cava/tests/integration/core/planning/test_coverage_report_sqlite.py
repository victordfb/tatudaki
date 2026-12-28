from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from cava.core.collection.domain.listing_details import Condition
from cava.core.identification.domain.product import ProductId
from cava.core.planning.application.queries.coverage_report import SourceCoverageView
from tests.coverage_world import HEADER, SOURCES, CoverageWorld

EAN_1, EAN_2, EAN_3, UNKNOWN_EAN = "0730143314442", "4006381333931", "4711081234562", "5901234123457"
LIST_3 = f"{HEADER}1;{EAN_1};;;;;\n1;{EAN_2};;;;;\n1;{EAN_3};;;;;\n"


@pytest.fixture
def world(tmp_path: Path) -> Iterator[CoverageWorld]:
    world = CoverageWorld(tmp_path / "cava.db")
    yield world
    world.dispose()


def three_products(world: CoverageWorld) -> tuple[ProductId, ProductId, ProductId]:
    return (
        world.product("One", EAN_1, brand="A", model="One"),
        world.product("Two", EAN_2, brand="A", model="Two"),
        world.product("Three", EAN_3, brand="A", model="Three"),
    )


def test_each_line_shows_the_sources_with_a_linked_fresh_offer(world: CoverageWorld) -> None:
    one, two, _ = three_products(world)
    world.listing("Kabum", one)
    world.listing("Kabum", two)
    world.listing("Pichau", two)

    view = world.report_view(LIST_3)

    assert [line.sources for line in view.lines] == [("Kabum",), ("Kabum", "Pichau"), ()]
    assert view.summary == "2/3 found on 4 sources"
    assert [line.products[0].name for line in view.lines] == ["One", "Two", "Three"]
    assert view.by_source == (
        SourceCoverageView("Kabum", 2),
        SourceCoverageView("Pichau", 1),
        SourceCoverageView("Terabyte", 0),
        SourceCoverageView("Mercado Livre", 0),
    )
    assert view.lines[2].problem is None


def test_sources_are_named_by_display_name_in_registration_order(world: CoverageWorld) -> None:
    one, *_ = three_products(world)
    world.listing("Mercado Livre", one)
    world.listing("Terabyte", one)

    view = world.report_view(LIST_3)

    assert view.lines[0].sources == ("Terabyte", "Mercado Livre")


def test_a_closed_unlinked_or_other_product_listing_gives_no_coverage(world: CoverageWorld) -> None:
    one, two, _ = three_products(world)
    world.listing("Kabum", one, closed=True)
    world.listing("Pichau", None)
    world.listing("Terabyte", two)

    view = world.report_view(LIST_3)

    assert view.lines[0].sources == ()
    assert view.lines[1].sources == ("Terabyte",)


def test_a_snapshot_without_a_price_gives_no_coverage(world: CoverageWorld) -> None:
    one, *_ = three_products(world)
    world.listing("Kabum", one, price=None, stock=0)

    assert world.report_view(LIST_3).lines[0].sources == ()


def test_the_newest_trusted_snapshot_decides_not_an_older_priced_one(world: CoverageWorld) -> None:
    one, *_ = three_products(world)
    listing = world.listing("Kabum", one, hours_ago=5)
    world.snapshot(listing, hours_ago=1, price=None, stock=0)

    assert world.report_view(LIST_3).lines[0].sources == ()


def test_the_age_limit_is_24_hours_inclusive(world: CoverageWorld) -> None:
    one, two, _ = three_products(world)
    world.listing("Kabum", one, hours_ago=24)
    world.listing("Kabum", two, hours_ago=24.01)

    view = world.report_view(LIST_3)

    assert [line.sources for line in view.lines] == [("Kabum",), (), ()]


def test_a_failing_source_does_not_count_however_recent(world: CoverageWorld) -> None:
    one, *_ = three_products(world)
    world.listing("Kabum", one)
    world.listing("Pichau", one)
    world.source_fails("Kabum")

    assert world.report_view(LIST_3).lines[0].sources == ("Pichau",)


def test_a_used_offer_counts_only_when_the_line_allows_used(world: CoverageWorld) -> None:
    one, two, _ = three_products(world)
    world.listing("Kabum", one, condition=Condition.USED)
    world.listing("Kabum", two, condition=Condition.USED)
    content = f"{HEADER}1;{EAN_1};;;;;sim\n1;{EAN_2};;;;;\n"

    view = world.report_view(content)

    assert [line.sources for line in view.lines] == [("Kabum",), ()]


def test_stock_zero_with_a_price_still_counts(world: CoverageWorld) -> None:
    one, *_ = three_products(world)
    world.listing("Kabum", one, stock=0)

    assert world.report_view(LIST_3).lines[0].sources == ("Kabum",)


def test_several_sellers_of_one_source_count_the_source_once(world: CoverageWorld) -> None:
    one, *_ = three_products(world)
    world.listing("Mercado Livre", one, seller="loja-a")
    world.listing("Mercado Livre", one, seller="loja-b")

    view = world.report_view(LIST_3)

    assert view.lines[0].sources == ("Mercado Livre",)
    assert view.by_source[3] == SourceCoverageView("Mercado Livre", 1)


def test_a_line_with_alternatives_is_covered_by_any_of_them(world: CoverageWorld) -> None:
    _, two, _ = three_products(world)
    world.listing("Pichau", two)
    content = f"{HEADER}1;{EAN_1};;;;{EAN_2};\n"

    view = world.report_view(content)

    assert [product.name for product in view.lines[0].products] == ["One", "Two"]
    assert view.lines[0].sources == ("Pichau",)


def test_an_unknown_product_is_not_found_and_nothing_is_created_or_watched(world: CoverageWorld) -> None:
    three_products(world)
    before = world.counts()
    content = f"{HEADER}1;{UNKNOWN_EAN};;Galax;RTX 4070;;\n"

    view = world.report_view(content)

    [line] = view.lines
    assert (line.products, line.problem, line.sources) == ((), "no_products", ())
    assert world.counts() == before
    assert before["watched_products"] == 0


def test_a_conflict_and_an_ambiguous_model_are_reported_with_the_detail(world: CoverageWorld) -> None:
    world.product("One", EAN_1, brand="Amd", mpn="M1")
    world.product("Two", EAN_2, brand="Amd", mpn="M2")
    world.product("Twin A", brand="Alfa", model="Bravo")
    world.product("Twin B", brand="Alfa", model="Bravo")
    content = f"{HEADER}1;{EAN_1};M2;Amd;;;\n1;;;Alfa;Bravo;;\n"

    view = world.report_view(content)

    assert [line.problem for line in view.lines] == ["identifier_conflict", "ambiguous_model"]
    assert all(line.detail and line.detail.startswith("item 1:") for line in view.lines)
    assert view.summary == "0/2 found on 4 sources"


def test_the_review_backlog_counts_a_listing_once_over_lines_that_share_a_product(world: CoverageWorld) -> None:
    one, two, _ = three_products(world)
    world.awaiting_review(one, product_ids=(two,))
    content = f"{HEADER}1;{EAN_1};;;;;\n1;{EAN_2};;;;;\n1;{EAN_1};;;;;\n"

    view = world.report_view(content)

    assert [line.awaiting_review for line in view.lines] == [1, 1, 1]
    assert view.review_backlog == 1


def test_review_items_of_products_outside_the_list_are_not_counted(world: CoverageWorld) -> None:
    _, _, three = three_products(world)
    world.awaiting_review(three)

    view = world.report_view(f"{HEADER}1;{EAN_1};;;;;\n1;{EAN_2};;;;;\n")

    assert (view.review_backlog, [line.awaiting_review for line in view.lines]) == (0, [0, 0])


def test_an_empty_database_reports_every_line_without_products(world: CoverageWorld) -> None:
    view = world.report_view(LIST_3)

    assert [line.problem for line in view.lines] == ["no_products"] * 3
    assert view.summary == "0/3 found on 4 sources"
    assert view.review_backlog == 0


def test_an_unreadable_list_gives_every_problem_and_reads_nothing(world: CoverageWorld) -> None:
    before = world.counts()

    unreadable = world.unreadable(f"{HEADER}0;;;A;B;;\nx;;;A;C;;\n")

    assert len(unreadable.problems) == 2
    assert world.counts() == before


def test_running_twice_gives_the_same_report_and_changes_nothing(world: CoverageWorld) -> None:
    one, *_ = three_products(world)
    world.listing("Kabum", one)
    before = world.counts()

    first, second = world.report_view(LIST_3), world.report_view(LIST_3)

    assert first == second
    assert world.counts() == before


def test_a_read_only_engine_over_the_same_file_can_read_and_cannot_write(tmp_path: Path) -> None:
    file = tmp_path / "cava.db"
    world = CoverageWorld(file)
    world.product("One", EAN_1, brand="A", model="One")
    world.dispose()
    engine = create_engine(f"sqlite:///file:{file.as_posix()}?mode=ro&uri=true")

    with engine.connect() as connection:
        assert connection.execute(text("select count(*) from products")).scalar_one() == 1
        with pytest.raises(OperationalError):
            connection.execute(text("delete from products"))
    engine.dispose()


def test_the_sources_registered_are_the_four_of_the_summary() -> None:
    assert [source.name for source in SOURCES] == ["Kabum", "Pichau", "Terabyte", "Mercado Livre"]
