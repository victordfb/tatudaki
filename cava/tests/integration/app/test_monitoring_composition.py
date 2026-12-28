import threading
from datetime import time
from pathlib import Path
from uuid import UUID, uuid7

import pytest
from sqlalchemy import Engine

from cava.app.composition_root import build_mediator, build_scheduler
from cava.app.database import create_database_engine, upgrade_database
from cava.app.monitoring_settings import MonitoringSettings
from cava.core.collection.infrastructure.in_memory import InMemorySourceConnectors
from cava.core.monitoring.application.commands.execute_monitoring_run import ExecuteMonitoringRun, UnknownMonitoringRun
from cava.core.monitoring.application.commands.run_monitoring_now import RunMonitoringNow
from cava.core.monitoring.application.commands.tick_schedule import ScheduleTicked, TickSchedule
from cava.core.monitoring.application.ports.run_launcher import RunLauncher
from cava.core.monitoring.application.ports.scheduler import Scheduler
from cava.core.monitoring.application.queries.list_monitoring_runs import InvalidMonitoringQuery, ListMonitoringRuns
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView
from cava.core.monitoring.domain.schedule import RunTimes
from cava.core.monitoring.infrastructure.in_app_scheduler import InAppScheduler
from cava.core.monitoring.infrastructure.inline_run_launcher import DeferredRunLauncher
from cava.core.planning.application.commands.replan_shopping_list import ReplanShoppingList, UnknownShoppingList
from cava.core.planning.application.queries.list_saved_shopping_lists import ListSavedShoppingLists
from cava.core.planning.infrastructure.in_memory import (
    InMemoryCashbackCatalog,
    InMemoryCouponCatalog,
    InMemoryOfferCatalog,
)
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from tests.monitoring_world import RecordingListener, sao_paulo


@pytest.fixture
def engine(tmp_path: Path) -> Engine:
    engine = create_database_engine(tmp_path / "cava.db")
    upgrade_database(engine)
    return engine


def build(
    engine: Engine,
    clock: FakeClock,
    *,
    settings: MonitoringSettings | None = None,
    launcher: RunLauncher | None = None,
    listener: RecordingListener | None = None,
) -> Mediator:
    return build_mediator(
        engine=engine,
        clock=clock,
        offer_catalog=InMemoryOfferCatalog((), ()),
        coupon_catalog=InMemoryCouponCatalog(),
        cashback_catalog=InMemoryCashbackCatalog(),
        source_connectors=InMemorySourceConnectors({}),
        monitoring_settings=settings,
        run_launcher=launcher,
        run_listener=listener,
    )


def test_the_monitoring_messages_and_the_planning_additions_are_registered(engine: Engine) -> None:
    mediator = build(engine, FakeClock(sao_paulo(27, 9)))
    unknown_run, unknown_list = uuid7(), uuid7()

    assert mediator.send(ListMonitoringRuns()) == Ok(())
    assert mediator.send(ListMonitoringRuns(limit=0)) == Err(
        InvalidMonitoringQuery(("the limit must be at least 1, got 0",))
    )
    assert mediator.send(ExecuteMonitoringRun(unknown_run)) == Err(UnknownMonitoringRun(unknown_run))
    assert mediator.send(ReplanShoppingList(unknown_list)) == Err(UnknownShoppingList(unknown_list))
    assert mediator.send(ListSavedShoppingLists()) == Ok(())
    ticked = mediator.send(TickSchedule())
    assert ticked == Ok(ScheduleTicked(0, None))
    now = mediator.send(RunMonitoringNow())
    assert isinstance(now, Ok)


def test_a_manual_run_goes_through_the_default_threaded_launcher_and_finishes_on_another_thread(
    engine: Engine,
) -> None:
    finished_on: list[threading.Thread] = []
    done = threading.Event()

    class SignalingListener(RecordingListener):
        def run_finished(self, run: MonitoringRunView) -> None:
            super().run_finished(run)
            finished_on.append(threading.current_thread())
            done.set()

    listener = SignalingListener()
    mediator = build(engine, FakeClock(sao_paulo(27, 9)), listener=listener)

    started = mediator.send(RunMonitoringNow())

    assert isinstance(started, Ok)
    assert started.value.status == "running"
    assert done.wait(timeout=30)
    [told] = listener.told
    assert (told.run_id, told.status, told.trigger) == (started.value.run_id, "completed", "manual")
    assert finished_on[0] is not threading.current_thread()
    listed = mediator.send(ListMonitoringRuns())
    assert isinstance(listed, Ok)
    assert [(run.run_id, run.status) for run in listed.value] == [(started.value.run_id, "completed")]


def test_the_gate_is_released_when_the_run_ends_so_the_next_run_starts(engine: Engine) -> None:
    clock = FakeClock(sao_paulo(27, 9))
    launcher = DeferredRunLauncher(lambda run_id: mediator.send(ExecuteMonitoringRun(run_id)))
    mediator = build(engine, clock, launcher=launcher)

    first = mediator.send(RunMonitoringNow())
    second = mediator.send(RunMonitoringNow())
    launcher.run_all()
    third = mediator.send(RunMonitoringNow())

    assert isinstance(first, Ok)
    assert isinstance(second, Ok)
    assert isinstance(third, Ok)
    assert (first.value.status, second.value.status, third.value.status) == ("running", "skipped", "running")
    assert launcher.pending == [third.value.run_id]


def test_the_run_times_of_the_settings_decide_the_schedule(engine: Engine) -> None:
    clock = FakeClock(sao_paulo(27, 8))
    launcher = DeferredRunLauncher(lambda run_id: mediator.send(ExecuteMonitoringRun(run_id)))
    settings = MonitoringSettings(RunTimes((time(9, 30),)))
    mediator = build(engine, clock, settings=settings, launcher=launcher)
    assert isinstance(mediator.send(TickSchedule(starting=True)), Ok)
    launcher.run_all()

    clock.set(sao_paulo(27, 9, 30, 10))
    ticked = mediator.send(TickSchedule())

    assert isinstance(ticked, Ok)
    assert ticked.value.run is not None
    assert (ticked.value.run.trigger, ticked.value.run.due_at) == ("scheduled", sao_paulo(27, 9, 30))
    launcher.run_all()
    clock.set(sao_paulo(27, 11, 0, 10))
    assert mediator.send(TickSchedule()) == Ok(ScheduleTicked(0, None))


def test_the_default_run_times_are_the_five_a_day(engine: Engine) -> None:
    clock = FakeClock(sao_paulo(27, 8))
    launcher = DeferredRunLauncher(lambda run_id: mediator.send(ExecuteMonitoringRun(run_id)))
    mediator = build(engine, clock, launcher=launcher)
    mediator.send(TickSchedule(starting=True))
    launcher.run_all()

    due: list[object] = []
    for hour in (11, 14, 17, 20):
        clock.set(sao_paulo(27, hour, 0, 10))
        ticked = mediator.send(TickSchedule())
        assert isinstance(ticked, Ok)
        assert ticked.value.run is not None
        due.append(ticked.value.run.due_at)
        launcher.run_all()

    assert due == [sao_paulo(27, hour) for hour in (11, 14, 17, 20)]


def test_the_scheduler_is_built_for_the_mediator_and_starts_with_a_catch_up_tick(engine: Engine) -> None:
    clock = FakeClock(sao_paulo(27, 9))
    launcher = DeferredRunLauncher(lambda run_id: mediator.send(ExecuteMonitoringRun(run_id)))
    mediator = build(engine, clock, launcher=launcher)

    scheduler: Scheduler = build_scheduler(mediator, clock)
    scheduler.start()
    scheduler.stop()

    assert isinstance(scheduler, InAppScheduler)
    [pending] = launcher.pending
    listed = mediator.send(ListMonitoringRuns())
    assert isinstance(listed, Ok)
    assert [(run.run_id, run.trigger, run.status) for run in listed.value] == [(pending, "catch_up", "running")]
    assert not any(thread.name == "monitoring-scheduler" and thread.is_alive() for thread in threading.enumerate())


def test_a_listener_is_told_of_a_skipped_run(engine: Engine) -> None:
    listener = RecordingListener()
    launcher = DeferredRunLauncher(lambda run_id: mediator.send(ExecuteMonitoringRun(run_id)))
    mediator = build(engine, FakeClock(sao_paulo(27, 9)), launcher=launcher, listener=listener)
    mediator.send(RunMonitoringNow())

    skipped = mediator.send(RunMonitoringNow())

    assert isinstance(skipped, Ok)
    assert listener.told == [skipped.value]


def test_a_run_id_is_a_uuid_in_the_views(engine: Engine) -> None:
    mediator = build(engine, FakeClock(sao_paulo(27, 9)), launcher=DeferredRunLauncher(lambda run_id: None))

    started = mediator.send(RunMonitoringNow())

    assert isinstance(started, Ok)
    assert isinstance(started.value.run_id, UUID)
