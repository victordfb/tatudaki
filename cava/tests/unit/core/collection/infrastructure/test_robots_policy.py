from datetime import timedelta

import pytest

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer
from cava.core.collection.infrastructure.browser.robots_policy import RobotsPolicy
from cava.core.shared_kernel.result import Err, Ok

CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"
SITE = "https://shop.example"


def policy(body: str, status: int = 200) -> RobotsPolicy:
    result = RobotsPolicy.from_answer(RobotsAnswer(status, body), CHROME)
    assert isinstance(result, Ok)
    return result.value


@pytest.mark.parametrize(
    ("rule", "path", "allowed"),
    [
        ("Disallow: /cart", "/cart/1", False),
        ("Disallow: /cart", "/product/1", True),
        ("Disallow: /*?sort=", "/list?sort=price", False),
        ("Disallow: /*?sort=", "/list?page=2", True),
        ("Disallow: /*.pdf$", "/manual.pdf", False),
        ("Disallow: /*.pdf$", "/manual.pdf?download=1", True),
        ("Disallow: /search$", "/search", False),
        ("Disallow: /search$", "/search/ryzen", True),
        ("Disallow: /\nAllow: /product/", "/product/1", True),
        ("Disallow: /\nAllow: /product/", "/cart", False),
        ("Allow: /product/\nDisallow: /product/private", "/product/private/1", False),
        ("Disallow:", "/anything", True),
        ("Disallow: /", "/", False),
    ],
)
def test_rules_with_wildcards_and_longest_match(rule: str, path: str, allowed: bool) -> None:
    assert policy(f"User-agent: *\n{rule}\n").allows(SITE + path) is allowed


def test_rules_for_other_robots_do_not_apply() -> None:
    assert policy("User-agent: Googlebot\nDisallow: /\n").allows(f"{SITE}/product/1")


def test_rules_naming_the_browser_apply() -> None:
    rules = policy("User-agent: *\nDisallow:\n\nUser-agent: Chrome\nDisallow: /product\n")

    assert not rules.allows(f"{SITE}/product/1")


@pytest.mark.parametrize("status", [400, 401, 403, 404, 410])
def test_a_missing_file_restricts_nothing(status: int) -> None:
    rules = policy("User-agent: *\nDisallow: /\n", status)

    assert rules.allows(f"{SITE}/anything")
    assert rules.crawl_delay is None


@pytest.mark.parametrize("status", [429, 500, 503])
def test_a_failing_server_gives_no_policy(status: int) -> None:
    result = RobotsPolicy.from_answer(RobotsAnswer(status, ""), CHROME)

    assert isinstance(result, Err)
    assert result.error.kind is FailureKind.UNREACHABLE
    assert str(status) in result.error.detail


@pytest.mark.parametrize(("line", "delay"), [("Crawl-delay: 1", 1), ("Crawl-delay: 10", 10), ("Crawl-delay: 0.5", 0.5)])
def test_the_crawl_delay_is_read(line: str, delay: float) -> None:
    assert policy(f"User-agent: *\n{line}\n").crawl_delay == timedelta(seconds=delay)


@pytest.mark.parametrize(
    "body", ["", "User-agent: *\nDisallow: /cart\n", "Crawl-delay: soon", "<html>not robots</html>"]
)
def test_a_file_without_a_usable_delay_has_none(body: str) -> None:
    assert policy(body).crawl_delay is None


@pytest.mark.parametrize("delay", ["nan", "0", "-5", "-1e300", "-inf"])
def test_a_meaningless_crawl_delay_does_not_break_the_source(delay: str) -> None:
    rules = policy(f"User-agent: *\nCrawl-delay: {delay}\n")

    assert rules.crawl_delay is None
    assert rules.allows(f"{SITE}/product/1")


def refusal(body: str) -> ConnectorFailure:
    result = RobotsPolicy.from_answer(RobotsAnswer(200, body), CHROME)
    assert isinstance(result, Err)
    return result.error


@pytest.mark.parametrize("delay", ["60", "60.0", "59.9"])
def test_a_crawl_delay_up_to_a_minute_is_accepted(delay: str) -> None:
    assert policy(f"User-agent: *\nCrawl-delay: {delay}\n").crawl_delay == timedelta(seconds=float(delay))


@pytest.mark.parametrize("delay", ["60.5", "60.001", "86400", "1e300"])
def test_a_longer_crawl_delay_rules_the_site_out(delay: str) -> None:
    failure = refusal(f"User-agent: *\nCrawl-delay: {delay}\n")

    assert failure.kind is FailureKind.DISALLOWED
    assert f"{float(delay):g} s" in failure.detail
    assert "60 s" in failure.detail


@pytest.mark.parametrize(
    "line",
    [
        "Crawl-delay: inf",
        "Crawl-delay: Infinity",
        "crawl-delay : inf  # please",
        "CRAWL-DELAY:1e999",
    ],
)
def test_an_infinite_crawl_delay_rules_the_site_out(line: str) -> None:
    failure = refusal(f"User-agent: *\r\nDisallow: /cart\r\n{line}\r\n")

    assert failure.kind is FailureKind.DISALLOWED
    assert "60 s" in failure.detail


def test_only_the_delay_for_this_browser_counts() -> None:
    others = "User-agent: Googlebot\nCrawl-delay: 86400\n\nUser-agent: *\nCrawl-delay: 5\n"
    ours = "User-agent: *\nCrawl-delay: 5\n\nUser-agent: Chrome\nCrawl-delay: inf\n"

    assert policy(others).crawl_delay == timedelta(seconds=5)
    assert refusal(ours).kind is FailureKind.DISALLOWED
