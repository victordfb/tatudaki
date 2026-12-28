import logging

import pytest

from cava.core.monitoring.infrastructure.composite_run_listener import CompositeRunListener
from tests.monitoring_world import RecordingListener
from tests.watchlists_world import a_run


def test_every_listener_is_told_the_same_run_in_order() -> None:
    order: list[str] = []

    class Named(RecordingListener):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

        def run_finished(self, run):
            order.append(self.name)
            super().run_finished(run)

    first, second = Named("first"), Named("second")
    run = a_run("completed")

    CompositeRunListener(first, second).run_finished(run)

    assert order == ["first", "second"]
    assert first.told == [run]
    assert second.told == [run]


def test_a_failing_listener_does_not_stop_the_next_and_is_logged(caplog: pytest.LogCaptureFixture) -> None:
    broken = RecordingListener(error=RuntimeError("boom"))
    healthy = RecordingListener()
    run = a_run("completed")

    with caplog.at_level(logging.ERROR):
        CompositeRunListener(broken, healthy).run_finished(run)

    assert healthy.told == [run]
    [record] = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert "RecordingListener" in record.getMessage()
    assert str(run.run_id) in record.getMessage()
    assert record.exc_info is not None


def test_the_last_listener_failing_changes_nothing_for_the_caller() -> None:
    CompositeRunListener(RecordingListener(), RecordingListener(error=ValueError("late"))).run_finished(a_run("failed"))


def test_both_listeners_failing_are_both_logged(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR):
        CompositeRunListener(
            RecordingListener(error=RuntimeError("one")), RecordingListener(error=RuntimeError("two"))
        ).run_finished(a_run("completed"))

    assert len([r for r in caplog.records if r.levelno == logging.ERROR]) == 2


def test_no_listener_is_fine() -> None:
    CompositeRunListener().run_finished(a_run("completed"))
