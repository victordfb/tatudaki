from types import SimpleNamespace
from typing import Any

import pytest

from tests.conftest import names_live_tests, names_marker, pytest_collection_modifyitems


@pytest.mark.parametrize(
    ("mark_expression", "expected"),
    [
        ("", False),
        ("not browser", False),
        ("browser", False),
        ("delivery", False),
        ("live", True),
        ("live and not browser", True),
        ("not live", True),  # pytest itself then leaves the live tests out
    ],
)
def test_live_tests_must_be_named(mark_expression: str, expected: bool) -> None:
    assert names_live_tests(mark_expression) is expected


class FakeItem:
    def __init__(self, *markers: str) -> None:
        self.markers = list(markers)

    def get_closest_marker(self, name: str) -> str | None:
        return name if name in self.markers else None

    def add_marker(self, marker: pytest.MarkDecorator) -> None:
        self.markers.append(marker.name)


@pytest.mark.parametrize(
    ("mark_expression", "live_markers"),
    [("", ["live", "skip"]), ("not browser", ["live", "skip"]), ("live", ["live"])],
)
def test_only_live_tests_are_skipped(mark_expression: str, live_markers: list[str]) -> None:
    config: Any = SimpleNamespace(option=SimpleNamespace(markexpr=mark_expression))
    live, browser, plain = FakeItem("live"), FakeItem("browser"), FakeItem()
    items: Any = [live, browser, plain]

    pytest_collection_modifyitems(config, items)

    assert (live.markers, browser.markers, plain.markers) == (live_markers, ["browser"], [])


@pytest.mark.parametrize(
    ("mark_expression", "expected"),
    [
        ("", False),
        ("not browser", False),
        ("live", False),
        ("coverage_report", True),
        ("coverage_report and not browser", True),
        ("not coverage_report", True),
        ("coverage_reports", False),
        ("live or coverage_report", True),
    ],
)
def test_the_coverage_report_must_be_named(mark_expression: str, expected: bool) -> None:
    assert names_marker(mark_expression, "coverage_report") is expected


def test_naming_one_opt_in_marker_does_not_name_the_other() -> None:
    assert names_marker("live", "coverage_report") is False
    assert names_marker("coverage_report", "live") is False
    assert names_live_tests("coverage_report") is False


@pytest.mark.parametrize(
    ("mark_expression", "report_markers", "live_markers"),
    [
        ("", ["coverage_report", "skip"], ["live", "skip"]),
        ("not browser", ["coverage_report", "skip"], ["live", "skip"]),
        ("coverage_report", ["coverage_report"], ["live", "skip"]),
        ("live", ["coverage_report", "skip"], ["live"]),
        ("live or coverage_report", ["coverage_report"], ["live"]),
    ],
)
def test_each_opt_in_marker_is_skipped_unless_named(
    mark_expression: str, report_markers: list[str], live_markers: list[str]
) -> None:
    config: Any = SimpleNamespace(option=SimpleNamespace(markexpr=mark_expression))
    report, live, plain = FakeItem("coverage_report"), FakeItem("live"), FakeItem()
    items: Any = [report, live, plain]

    pytest_collection_modifyitems(config, items)

    assert (report.markers, live.markers, plain.markers) == (report_markers, live_markers, [])
