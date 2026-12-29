import re
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import mediatr
import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure
from cava.core.collection.infrastructure.browser.calculator_script import CalculatorScript, OpenPage
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from cava.core.shared_kernel.result import Err, Ok, Result

_KABUM_PAGES = Path(__file__).parent / "fixtures" / "kabum"
_PICHAU_PAGES = Path(__file__).parent / "fixtures" / "pichau"
_TERABYTE_PAGES = Path(__file__).parent / "fixtures" / "terabyte"
_MERCADO_LIVRE_PAGES = Path(__file__).parent / "fixtures" / "mercado_livre"
_AMAZON_BR_PAGES = Path(__file__).parent / "fixtures" / "amazon_br"
_MAGAZINE_LUIZA_PAGES = Path(__file__).parent / "fixtures" / "magazine_luiza"


@pytest.fixture(autouse=True)
def isolated_mediatr_registry() -> Iterator[None]:
    saved_handlers = dict(mediatr.__handlers__)
    mediatr.__handlers__.clear()
    yield
    mediatr.__handlers__.clear()
    mediatr.__handlers__.update(saved_handlers)


_OPT_IN_MARKERS = {
    "live": "reads a real site; ask for it with `-m live`",
    "coverage_report": "reads the local database of collected data; ask for it with `-m coverage_report`",
}


def names_marker(mark_expression: str, marker: str) -> bool:
    return re.search(rf"\b{re.escape(marker)}\b", mark_expression) is not None


def names_live_tests(mark_expression: str) -> bool:
    return names_marker(mark_expression, "live")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Opt-in tests run only when asked for by name: live ones read a real site, the coverage report the local data.

    A default `-m "not live"` in the settings would not do: `-m "not browser"` replaces it.
    """
    for marker, reason in _OPT_IN_MARKERS.items():
        if names_marker(config.option.markexpr, marker):
            continue
        for item in items:
            if item.get_closest_marker(marker) is not None:
                item.add_marker(pytest.mark.skip(reason=reason))


def kabum_page(name: str) -> str:
    return (_KABUM_PAGES / f"{name}.html").read_text(encoding="utf-8")


def pichau_page(name: str) -> str:
    return (_PICHAU_PAGES / f"{name}.html").read_text(encoding="utf-8")


def pichau_promotions_page(variant: str = "") -> str:
    """The saved promotions page: no variant is the page with PICH5, `empty` and `unreadable` are the others."""
    return pichau_page("promotions" + (f"_{variant}" if variant else ""))


def terabyte_page(name: str) -> str:
    return (_TERABYTE_PAGES / f"{name}.html").read_text(encoding="utf-8")


def mercado_livre_page(name: str) -> str:
    return (_MERCADO_LIVRE_PAGES / f"{name}.html").read_text(encoding="utf-8")


def amazon_br_page(name: str) -> str:
    return (_AMAZON_BR_PAGES / f"{name}.html").read_text(encoding="utf-8")


def magazine_luiza_page(name: str) -> str:
    return (_MAGAZINE_LUIZA_PAGES / f"{name}.html").read_text(encoding="utf-8")


def changed(html: str, old: str, new: str) -> str:
    """A variant of a saved page; the text to change must be there exactly once."""
    assert html.count(old) == 1, f"{old!r} is {html.count(old)} times in the page"
    return html.replace(old, new)


class SavedPages:
    """A `PageReader` over pages given by the test; it records what was read, and an unknown address is an error."""

    def __init__(self, loaded_at: datetime = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)) -> None:
        self.loaded_at = loaded_at
        self.reads: list[str] = []
        self.scripts: list[CalculatorScript] = []
        self._answers: dict[str, tuple[str, int, str] | ConnectorFailure] = {}
        self._script_answer: str | ConnectorFailure | None = None

    def serve(self, url: str, html: str, *, status: int = 200, final_url: str | None = None) -> None:
        self._answers[url] = (html, status, final_url or url)

    def fail(self, url: str, failure: ConnectorFailure) -> None:
        self._answers[url] = failure

    def serve_script(self, html: str) -> None:
        """The page that every script ends on."""
        self._script_answer = html

    def fail_script(self, failure: ConnectorFailure) -> None:
        self._script_answer = failure

    def run(self, script: CalculatorScript) -> Result[LoadedPage, ConnectorFailure]:
        self.scripts.append(script)
        answer = self._script_answer
        assert answer is not None, "the test gave no page for the scripts"
        if isinstance(answer, ConnectorFailure):
            return Err(answer)
        return Ok(LoadedPage(_last_address(script), _last_address(script), 200, answer, self.loaded_at))

    def read(self, url: str, wait_for: str | None = None) -> Result[LoadedPage, ConnectorFailure]:
        assert wait_for is None, "the embedded data comes with the page, so there is nothing to wait for"
        self.reads.append(url)
        answer = self._answers[url]
        if isinstance(answer, ConnectorFailure):
            return Err(answer)
        html, status, final_url = answer
        return Ok(LoadedPage(url, final_url, status, html, self.loaded_at))


def _last_address(script: CalculatorScript) -> str:
    opened = [step.url for step in script.steps if isinstance(step, OpenPage)]
    return opened[-1]
