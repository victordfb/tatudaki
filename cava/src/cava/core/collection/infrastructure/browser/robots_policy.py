import math
import sys
from datetime import timedelta
from http import HTTPStatus

from protego import Protego

from cava.core.collection.domain.connector_failure import ConnectorFailure, FailureKind
from cava.core.collection.infrastructure.browser.page_loader import RobotsAnswer
from cava.core.shared_kernel.result import Err, Ok, Result

MAXIMUM_CRAWL_DELAY = timedelta(seconds=60)  # a slower site is not read, so that it does not hold up the others


class RobotsPolicy:
    """What a site's robots.txt lets one user agent read."""

    def __init__(self, rules: Protego, user_agent: str) -> None:
        self._rules = rules
        self._user_agent = user_agent

    @classmethod
    def from_answer(cls, answer: RobotsAnswer, user_agent: str) -> Result[RobotsPolicy, ConnectorFailure]:
        """RFC 9309: a missing file (4xx) restricts nothing, a failing server forbids everything.

        429 is a 4xx, but it asks for fewer requests, so it counts as a failing server.
        A crawl delay above `MAXIMUM_CRAWL_DELAY` rules the site out too: reading it faster is not an option.
        """
        if HTTPStatus.OK <= answer.status < HTTPStatus.MULTIPLE_CHOICES:
            return cls(Protego.parse(_with_finite_delays(answer.body)), user_agent)._require_acceptable_delay()
        if (
            HTTPStatus.BAD_REQUEST <= answer.status < HTTPStatus.INTERNAL_SERVER_ERROR
            and answer.status != HTTPStatus.TOO_MANY_REQUESTS
        ):
            return Ok(cls(Protego.parse(""), user_agent))
        return Err(ConnectorFailure(FailureKind.UNREACHABLE, f"robots.txt answered HTTP {answer.status}"))

    @property
    def crawl_delay(self) -> timedelta | None:
        seconds = self._requested_delay_seconds
        return timedelta(seconds=seconds) if seconds > 0 else None

    def allows(self, url: str) -> bool:
        return self._rules.can_fetch(url, self._user_agent)

    @property
    def _requested_delay_seconds(self) -> float:
        """0 when the file asks for no delay or for a meaningless one (negative or `nan`)."""
        seconds = self._rules.crawl_delay(self._user_agent)
        return seconds if seconds is not None and seconds > 0 else 0.0

    def _require_acceptable_delay(self) -> Result[RobotsPolicy, ConnectorFailure]:
        # Compared as seconds: a timedelta overflows on the huge values a file may hold.
        seconds, maximum = self._requested_delay_seconds, MAXIMUM_CRAWL_DELAY.total_seconds()
        if seconds <= maximum:
            return Ok(self)
        return Err(
            ConnectorFailure(
                FailureKind.DISALLOWED,
                f"robots.txt asks for {seconds:.15g} s between pages, above the limit of {maximum:g} s",
            )
        )


def _with_finite_delays(body: str) -> str:
    """Protego drops an infinite delay as if the file asked for none; a huge finite one keeps its meaning."""
    return "\n".join(_with_finite_delay(line) for line in body.splitlines())


def _with_finite_delay(line: str) -> str:
    name, _, value = line.partition("#")[0].partition(":")
    if name.strip().lower() == "crawl-delay" and _is_infinite(value):
        return f"{name}: {sys.float_info.max}"
    return line


def _is_infinite(value: str) -> bool:
    try:
        return float(value) == math.inf
    except ValueError:
        return False
