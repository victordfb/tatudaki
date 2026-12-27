from types import SimpleNamespace
from typing import Any

import pytest

from tests.conftest import names_live_tests, pytest_collection_modifyitems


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
