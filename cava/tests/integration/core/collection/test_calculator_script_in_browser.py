"""Calculator scripts on a real Chromium, against a server on 127.0.0.1 and never a real site (R1)."""

import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserContext, BrowserType

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.domain.source import SourceId
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.calculator_script import (
    CalculatorScript,
    Click,
    Fill,
    OpenPage,
    WaitFor,
)
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer
from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.browser.playwright_page_loader import PlaywrightPageLoader, open_page_loader
from cava.core.collection.infrastructure.browser.polite_page_reader import PolitePageReader
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok, Result

KABUM = SourceId("kabum")
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)

pytestmark = [pytest.mark.browser, pytest.mark.usefixtures("chromium")]

PRODUCT_PAGE = """<body>
<input id="qty"><button id="add" onclick="
  document.cookie = 'cart=' + document.getElementById('qty').value + '; path=/';
  document.getElementById('out').textContent = 'added ' + document.getElementById('qty').value">Comprar</button>
<p id="out"></p></body>"""
CART_PAGE = """<body>
<input id="cep"><button id="go" onclick="
  setTimeout(() => {
    document.getElementById('res').innerHTML = '<b class=fee>R$ 10,00</b> to ' + document.getElementById('cep').value;
  }, 100)">Calcular</button>
<div id="res"></div></body>"""


@dataclass(frozen=True)
class Request:
    path: str
    cookie: str | None


class Shop:
    """A small web shop; a path without an answer is a 404, robots.txt included."""

    def __init__(self) -> None:
        self.pages: dict[str, tuple[str, Mapping[str, str]]] = {
            "/product": (PRODUCT_PAGE, {}),
            "/cart": (CART_PAGE, {}),
            "/robots.txt": ("", {}),
        }
        self.requests: list[Request] = []
        shop = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_GET(self) -> None:
                if self.path != "/favicon.ico":
                    shop.requests.append(Request(self.path, self.headers.get("Cookie")))
                body, headers = shop.pages.get(self.path, ("<p>not found</p>", {}))
                status = 200 if self.path in shop.pages else 404
                data = body.encode()
                try:
                    self.send_response(status)
                    for name, value in headers.items():
                        self.send_header(name, value)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            def log_message(self, format: str, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def paths(self) -> list[str]:
        return [request.path for request in self.requests]

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()


@pytest.fixture
def shop() -> Iterator[Shop]:
    shop = Shop()
    yield shop
    shop.close()


@dataclass
class Launches:
    persistent: list[BrowserContext] = field(default_factory=list)
    persistent_directories: list[Path] = field(default_factory=list)
    throwaway: list[Browser] = field(default_factory=list)
    throwaway_options: list[dict[str, Any]] = field(default_factory=list)


@pytest.fixture
def launches(monkeypatch: pytest.MonkeyPatch) -> Launches:
    recorded = Launches()
    launch_persistent, launch = BrowserType.launch_persistent_context, BrowserType.launch

    def spy_persistent(self: BrowserType, user_data_dir: Path, **options: Any) -> BrowserContext:
        context = launch_persistent(self, user_data_dir, **{**options, "headless": True})
        recorded.persistent.append(context)
        recorded.persistent_directories.append(Path(user_data_dir))
        return context

    def spy(self: BrowserType, **options: Any) -> Browser:
        browser = launch(self, **{**options, "headless": True})
        recorded.throwaway.append(browser)
        recorded.throwaway_options.append(options)
        return browser

    monkeypatch.setattr(BrowserType, "launch_persistent_context", spy_persistent)
    monkeypatch.setattr(BrowserType, "launch", spy)
    return recorded


@pytest.fixture
def settings(tmp_path: Path) -> BrowserSettings:
    return BrowserSettings(tmp_path / "profiles", navigation_timeout=timedelta(seconds=3))


@pytest.fixture
def loader(settings: BrowserSettings, launches: Launches) -> Iterator[PlaywrightPageLoader]:
    with open_page_loader(settings, KABUM, FakeClock(NOW)) as loader:
        yield loader


def calculation(shop: Shop, cep: str = "70000001") -> CalculatorScript:
    return CalculatorScript(
        (
            OpenPage(f"{shop.url}/product", wait_for="#qty"),
            Fill("#qty", "3"),
            Click("#add"),
            OpenPage(f"{shop.url}/cart", wait_for="#cep"),
            Fill("#cep", cep),
            Click("#go"),
            WaitFor(".fee"),
        )
    )


def instant_pacer() -> PagePacer:
    """Fake time that passes only by waiting, so that the tests do not wait for real."""
    clock = {"now": 0.0}

    def sleep(seconds: float) -> None:
        clock["now"] += seconds

    return PagePacer(monotonic=lambda: clock["now"], sleep=sleep)


def page_of(result: Result[LoadedPage, ConnectorFailure]) -> LoadedPage:
    assert isinstance(result, Ok), result
    return result.value


def failure_of(result: Result[LoadedPage, ConnectorFailure]) -> ConnectorFailure:
    assert isinstance(result, Err), result
    return result.error


def test_a_script_fills_clicks_and_waits_and_returns_the_page_after_its_last_step(
    shop: Shop, loader: PlaywrightPageLoader
) -> None:
    with loader.open_script_session() as session:
        pages = [session.run(step) for step in calculation(shop).steps]

    last = page_of(pages[-1])
    assert "R$ 10,00" in last.html
    assert "to 70000001" in last.html
    assert last.final_url == f"{shop.url}/cart"
    assert all(isinstance(page, Ok) for page in pages)
    assert last.loaded_at == NOW


def test_the_first_page_of_a_script_has_its_status_and_a_fill_keeps_the_page(
    shop: Shop, loader: PlaywrightPageLoader
) -> None:
    with loader.open_script_session() as session:
        opened = page_of(session.run(OpenPage(f"{shop.url}/missing")))
        after = page_of(session.run(WaitFor("body")))

    assert opened.status == 404
    assert after.final_url == f"{shop.url}/missing"


def test_a_missing_field_is_a_failure_and_not_a_hang(shop: Shop, loader: PlaywrightPageLoader) -> None:
    with loader.open_script_session() as session:
        page_of(session.run(OpenPage(f"{shop.url}/product")))
        filled = session.run(Fill("#nothing", "x"))
        clicked = session.run(Click("#nothing"))
        waited = session.run(WaitFor(".nothing"))

    assert [failure_of(answer).kind for answer in (filled, clicked, waited)] == [FailureKind.TIMEOUT] * 3


def test_a_script_runs_through_the_polite_reader_with_robots_and_pacing(
    shop: Shop, loader: PlaywrightPageLoader
) -> None:
    result = PolitePageReader(loader, instant_pacer()).run(calculation(shop))

    assert "R$ 10,00" in page_of(result).html
    assert shop.paths().count("/robots.txt") == 1
    assert shop.paths()[0] == "/robots.txt"


def test_a_disallowed_page_is_never_requested_by_a_script(shop: Shop, loader: PlaywrightPageLoader) -> None:
    shop.pages["/robots.txt"] = ("User-agent: *\nDisallow: /cart\n", {})

    result = PolitePageReader(loader, instant_pacer()).run(calculation(shop))

    assert failure_of(result).kind is FailureKind.DISALLOWED
    assert "/cart" not in shop.paths()


# The throwaway context


def test_the_script_runs_in_a_browser_with_no_profile_and_the_profile_context_is_not_launched_again(
    shop: Shop, loader: PlaywrightPageLoader, launches: Launches
) -> None:
    assert len(launches.persistent) == 1

    with loader.open_script_session() as session:
        page_of(session.run(OpenPage(f"{shop.url}/product")))

    assert len(launches.persistent) == 1
    assert len(launches.throwaway) == 1
    assert "user_data_dir" not in launches.throwaway_options[0]


def test_the_throwaway_browser_is_closed_when_the_session_ends(
    shop: Shop, loader: PlaywrightPageLoader, launches: Launches
) -> None:
    with loader.open_script_session() as session:
        page_of(session.run(OpenPage(f"{shop.url}/product")))
        assert launches.throwaway[0].is_connected()

    assert not launches.throwaway[0].is_connected()


def test_the_throwaway_browser_is_closed_when_the_script_fails_or_raises(
    shop: Shop, loader: PlaywrightPageLoader, launches: Launches
) -> None:
    with loader.open_script_session() as session:
        assert isinstance(session.run(Click("#nothing")), Err)
    with pytest.raises(RuntimeError, match="boom"), loader.open_script_session():
        raise RuntimeError("boom")

    assert [browser.is_connected() for browser in launches.throwaway] == [False, False]


def test_cookies_of_the_profile_are_not_sent_by_the_script_and_the_script_leaves_none_in_the_profile(
    shop: Shop, loader: PlaywrightPageLoader, launches: Launches
) -> None:
    shop.pages["/profile-cookie"] = ("<p>set</p>", {"Set-Cookie": "profile=1; Path=/"})
    page_of(loader.load(f"{shop.url}/profile-cookie", None))

    with loader.open_script_session() as session:
        page_of(session.run(OpenPage(f"{shop.url}/product")))
        page_of(session.run(Fill("#qty", "3")))
        page_of(session.run(Click("#add")))
        page_of(session.run(OpenPage(f"{shop.url}/cart")))
    page_of(loader.load(f"{shop.url}/cart", None))

    assert shop.paths() == ["/profile-cookie", "/product", "/cart", "/cart"]
    script_visit, profile_visit = shop.requests[2], shop.requests[3]
    assert script_visit.cookie == "cart=3"  # its own cart, and nothing of the profile
    assert profile_visit.cookie == "profile=1"  # nothing of the script's cart
    names = {cookie["name"] for cookie in launches.persistent[0].cookies()}
    assert names == {"profile"}


def test_two_scripts_share_nothing(shop: Shop, loader: PlaywrightPageLoader) -> None:
    with loader.open_script_session() as first:
        page_of(first.run(OpenPage(f"{shop.url}/product")))
        page_of(first.run(Fill("#qty", "3")))
        page_of(first.run(Click("#add")))
    with loader.open_script_session() as second:
        page_of(second.run(OpenPage(f"{shop.url}/cart")))

    cart_visit = next(request for request in shop.requests if request.path == "/cart")
    assert cart_visit.cookie is None
