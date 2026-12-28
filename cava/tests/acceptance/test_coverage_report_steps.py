from collections.abc import Iterator
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.core.identification.domain.product import ProductId
from cava.core.planning.application.queries.coverage_report import CoverageReportView
from cava.core.planning.application.queries.read_shopping_list import UnreadableShoppingList
from tests.coverage_world import HEADER, CoverageWorld

scenarios("coverage_report.feature")

EANS = {"P1": "0730143314442", "P2": "4006381333931", "P3": "4711081234562", "P9": "5901234123457"}


class Scene:
    def __init__(self, world: CoverageWorld) -> None:
        self.world = world
        self.products: dict[str, ProductId] = {}
        self.view: CoverageReportView | None = None
        self.unreadable: UnreadableShoppingList | None = None
        self.before: dict[str, int] = {}

    @property
    def report(self) -> CoverageReportView:
        assert self.view is not None
        return self.view


@pytest.fixture
def scene(tmp_path: Path) -> Iterator[Scene]:
    world = CoverageWorld(tmp_path / "cava.db")
    yield Scene(world)
    world.dispose()


def names(text: str) -> list[str]:
    return [name for name in text.replace(" and ", ",").replace('"', "").replace(" ", "").split(",") if name]


def list_of(*product_names: str) -> str:
    return HEADER + "".join(f"1;{EANS[name]};;;;;\n" for name in product_names)


@given(parsers.parse("the products {product_names} exist"))
def products_exist(scene: Scene, product_names: str) -> None:
    for name in names(product_names):
        scene.products[name] = scene.world.product(name, EANS[name], brand="Brand", model=name)
    scene.before = scene.world.counts()


@given(parsers.parse('"{name}" has a fresh offer at "{source}"'))
def a_fresh_offer(scene: Scene, name: str, source: str) -> None:
    scene.world.listing(source, scene.products[name], hours_ago=1)
    scene.before = scene.world.counts()


@given(parsers.parse('"{name}" has an offer at "{source}" seen {hours:d} hours ago'))
def an_old_offer(scene: Scene, name: str, source: str, hours: int) -> None:
    scene.world.listing(source, scene.products[name], hours_ago=hours)
    scene.before = scene.world.counts()


@given(parsers.parse('the source "{source}" is failing'))
def a_failing_source(scene: Scene, source: str) -> None:
    scene.world.source_fails(source)
    scene.before = scene.world.counts()


@given(parsers.parse('a listing waits for a person to say whether it is "{first}" or "{second}"'))
def a_listing_awaits_review(scene: Scene, first: str, second: str) -> None:
    scene.world.awaiting_review(scene.products[first], product_ids=(scene.products[second],))
    scene.before = scene.world.counts()


@when(parsers.re(r"the coverage report of a list of (?P<product_names>.+) is read"))
def the_report_of_a_list(scene: Scene, product_names: str) -> None:
    scene.view = scene.world.report_view(list_of(*names(product_names)))


@when("the coverage report of this text is read")
def the_report_of_a_text(scene: Scene, docstring: str) -> None:
    scene.unreadable = scene.world.unreadable(docstring)


@then(parsers.parse('line {number:d} is covered by "{sources}"'))
def line_covered_by(scene: Scene, number: int, sources: str) -> None:
    assert scene.report.lines[number - 1].sources == tuple(sources.split(", "))


@then(parsers.parse("line {number:d} is covered by nothing"))
def line_covered_by_nothing(scene: Scene, number: int) -> None:
    assert scene.report.lines[number - 1].sources == ()


@then(parsers.parse('line {number:d} has the problem "{problem}"'))
def line_has_problem(scene: Scene, number: int, problem: str) -> None:
    assert scene.report.lines[number - 1].problem == problem


@then(parsers.parse('the summary is "{summary}"'))
def the_summary(scene: Scene, summary: str) -> None:
    assert scene.report.summary == summary


@then("no product was created and nothing is watched")
def nothing_changed(scene: Scene) -> None:
    assert scene.world.counts() == scene.before
    assert scene.world.counts()["watched_products"] == 0


@then(parsers.parse("the report is refused with {count:d} problems"))
def refused_with(scene: Scene, count: int) -> None:
    assert scene.unreadable is not None
    assert len(scene.unreadable.problems) == count


@then(parsers.parse("the review backlog is {count:d}"))
def the_backlog(scene: Scene, count: int) -> None:
    assert scene.report.review_backlog == count


@then(parsers.re(r"line (?P<number>\d+) awaits (?P<count>\d+) reviews?"))
def line_awaits(scene: Scene, number: str, count: str) -> None:
    assert scene.report.lines[int(number) - 1].awaiting_review == int(count)
