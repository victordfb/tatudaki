import threading
import time
from datetime import timedelta
from itertools import pairwise
from pathlib import Path

import pytest

from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.collection.infrastructure.browser.page_pacer import PagePacer


class FakeTime:
    def __init__(self, longest_sleep: float = float("inf")) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []
        self._longest_sleep = longest_sleep

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += min(seconds, self._longest_sleep)


def pacer_on(fake_time: FakeTime, interval: timedelta = timedelta(seconds=3)) -> PagePacer:
    return PagePacer(interval, monotonic=fake_time.monotonic, sleep=fake_time.sleep)


def load(pacer: PagePacer, fake_time: FakeTime, seconds: float = 0.0) -> tuple[float, float]:
    with pacer.page_load():
        started = fake_time.now
        fake_time.now += seconds
    return started, fake_time.now


def crash_after_5_seconds(fake_time: FakeTime) -> None:
    fake_time.now += 5
    raise RuntimeError("crash")


def test_the_first_load_does_not_wait() -> None:
    fake_time = FakeTime()

    load(pacer_on(fake_time), fake_time)

    assert fake_time.sleeps == []


def test_a_load_of_ten_seconds_is_followed_by_a_full_wait() -> None:
    fake_time = FakeTime()
    pacer = pacer_on(fake_time)

    _, first_ended = load(pacer, fake_time, 10)
    second_started, _ = load(pacer, fake_time)

    assert second_started - first_ended == 3


def test_time_already_passed_counts_towards_the_wait() -> None:
    fake_time = FakeTime()
    pacer = pacer_on(fake_time)
    load(pacer, fake_time)

    fake_time.now += 2
    load(pacer, fake_time)
    fake_time.now += 60
    load(pacer, fake_time)

    assert fake_time.sleeps == [1]


def test_a_sleep_that_returns_early_is_repeated() -> None:
    fake_time = FakeTime(longest_sleep=1)
    pacer = pacer_on(fake_time)

    _, ended = load(pacer, fake_time)
    started, _ = load(pacer, fake_time)

    assert started - ended >= 3
    assert len(fake_time.sleeps) == 3


def test_a_load_that_raises_still_counts_and_releases_the_turn() -> None:
    fake_time = FakeTime()
    pacer = pacer_on(fake_time)

    with pytest.raises(RuntimeError, match="crash"), pacer.page_load():
        crash_after_5_seconds(fake_time)
    ended = fake_time.now
    started, _ = load(pacer, fake_time)

    assert started - ended == 3


def test_two_sources_do_not_wait_for_each_other() -> None:
    fake_time = FakeTime()
    kabum, pichau = pacer_on(fake_time), pacer_on(fake_time)

    load(kabum, fake_time)
    load(pichau, fake_time)

    assert fake_time.sleeps == []


def test_a_source_can_load_while_another_one_is_loading() -> None:
    fake_time = FakeTime()
    kabum, pichau = pacer_on(fake_time), pacer_on(fake_time)
    pichau_loaded = threading.Event()

    def load_pichau() -> None:
        with pichau.page_load():
            pichau_loaded.set()

    with kabum.page_load():
        thread = threading.Thread(target=load_pichau, daemon=True)
        thread.start()
        assert pichau_loaded.wait(timeout=5)
    thread.join(timeout=5)


def test_threads_reading_one_source_never_load_at_the_same_time() -> None:
    fake_time = FakeTime()
    pacer = pacer_on(fake_time)
    guard = threading.Lock()
    loading = most_loading = 0
    loads: list[tuple[float, float]] = []

    def read_pages() -> None:
        nonlocal loading, most_loading
        for _ in range(3):
            with pacer.page_load():
                with guard:
                    loading += 1
                    most_loading = max(most_loading, loading)
                started = fake_time.now
                time.sleep(0.005)  # real time, so that the other thread gets a chance to break the rule
                fake_time.now += 1
                loads.append((started, fake_time.now))
                with guard:
                    loading -= 1

    threads = [threading.Thread(target=read_pages, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert most_loading == 1
    assert len(loads) == 6
    assert all(later[0] - earlier[1] >= 3 for earlier, later in pairwise(loads))


@pytest.mark.parametrize(("requested", "expected"), [(1, 3), (3, 3), (10, 10)])
def test_slowing_down_only_ever_lengthens_the_wait(requested: int, expected: int) -> None:
    fake_time = FakeTime()
    pacer = pacer_on(fake_time)

    _, ended = load(pacer, fake_time)
    pacer.slow_down_to(timedelta(seconds=requested))
    first_started, first_ended = load(pacer, fake_time)
    second_started, _ = load(pacer, fake_time)

    assert first_started - ended == expected
    assert second_started - first_ended == expected


@pytest.mark.parametrize("seconds", [2.999, 0, -1])
def test_an_interval_below_three_seconds_is_rejected(seconds: float, tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least 3 s"):
        PagePacer(timedelta(seconds=seconds))
    with pytest.raises(ValueError, match="at least 3 s"):
        BrowserSettings(tmp_path, minimum_page_interval=timedelta(seconds=seconds))


def test_a_longer_interval_is_accepted(tmp_path: Path) -> None:
    fake_time = FakeTime()
    settings = BrowserSettings(tmp_path, minimum_page_interval=timedelta(seconds=5))
    pacer = pacer_on(fake_time, settings.minimum_page_interval)

    load(pacer, fake_time)
    load(pacer, fake_time)

    assert fake_time.sleeps == [5]


def test_the_default_settings_are_headless_and_polite(tmp_path: Path) -> None:
    settings = BrowserSettings(tmp_path)

    assert settings.headless is True
    assert settings.navigation_timeout == timedelta(seconds=30)
    assert settings.minimum_page_interval == timedelta(seconds=3)


def test_a_navigation_timeout_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="positive"):
        BrowserSettings(tmp_path, navigation_timeout=timedelta(0))
