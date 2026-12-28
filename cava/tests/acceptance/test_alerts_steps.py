from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from cava.core.alerts.application.commands.mark_alert_seen import MarkAlertSeen
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel
from cava.core.collection.domain.source import Source
from cava.core.shared_kernel.result import Ok
from tests.alerts_stack import MERCADO_LIVRE, PICHAU, AlertsStack

scenarios("alerts.feature")


@dataclass
class World:
    stack: AlertsStack
    other: FakeAlertChannel = field(default_factory=lambda: FakeAlertChannel("other"))
    uses_other: bool = False
    sources: tuple[Source, ...] = (PICHAU, MERCADO_LIVRE)
    started: bool = False

    def ensure_started(self) -> None:
        if not self.started:
            self.stack.start(*self.sources, extra_channels=(self.other,) if self.uses_other else ())
            self.started = True


@pytest.fixture
def world(tmp_path: Path) -> World:
    return World(AlertsStack(tmp_path / "cava.db"))


@given(parsers.parse("Pichau gave results for {count:d} listings in its last healthy run"))
def pichau_was_healthy(world: World, count: int) -> None:
    world.ensure_started()
    world.stack.gives_results(PICHAU, count)
    world.stack.run()
    assert world.stack.alerts() == ()


@given("the Windows channel is working")
def windows_works(world: World) -> None:
    assert world.stack.channel.failure is None


@given("the Windows channel raises when it is asked to send")
def windows_raises(world: World) -> None:
    world.stack.channel.failure = OSError("no powershell")


@given("another channel is working")
def another_channel(world: World) -> None:
    world.uses_other = True
    world.started = False  # the channels are chosen when the application starts
    world.stack.start(*world.sources, extra_channels=(world.other,))
    world.started = True


@given("Mercado Livre shows a human-verification page in a run")
@when("Mercado Livre shows a human-verification page in a run")
def mercado_livre_human_check(world: World) -> None:
    world.ensure_started()
    world.stack.asks_for_a_human(MERCADO_LIVRE)
    world.stack.run()


@when("Pichau returns 0 results in the next run")
@when("Pichau returns 0 results again in the next run")
def pichau_returns_nothing(world: World) -> None:
    world.ensure_started()
    world.stack.gives_nothing(PICHAU)
    world.stack.run()


@when("Pichau gives results again in the next run")
def pichau_gives_results_again(world: World) -> None:
    world.stack.gives_results(PICHAU, 3)
    world.stack.run()


@when("Pichau shows a human-verification page in the next run")
def pichau_human_check(world: World) -> None:
    world.stack.asks_for_a_human(PICHAU)
    world.stack.run()


@when("the application restarts")
def the_application_restarts(world: World) -> None:
    world.stack.restart(*world.sources, extra_channels=(world.other,) if world.uses_other else ())


@when("the alert is marked as seen")
def mark_seen(world: World) -> None:
    [alert] = world.stack.alerts()
    marked = world.stack.mediator.send(MarkAlertSeen(alert.alert_id))
    assert isinstance(marked, Ok)


@then(parsers.parse('the in-app list has 1 alert "{title}" of type "{alert_type}" for "{subject}"'))
def one_alert(world: World, title: str, alert_type: str, subject: str) -> None:
    alerts = world.stack.alerts()
    assert [(a.title, a.type, a.subject) for a in alerts] == [(title, alert_type, subject)]


@then(parsers.parse("the Windows channel received {count:d} alert"))
@then(parsers.parse("the Windows channel received {count:d} alerts"))
def windows_received(world: World, count: int) -> None:
    assert len(world.stack.channel.sent) == count


@then(parsers.parse("the other channel received {count:d} alert"))
def other_received(world: World, count: int) -> None:
    assert len(world.other.sent) == count


@then(parsers.parse('the delivery of that alert by "{channel}" failed with "{failure_type}"'))
def delivery_failed(world: World, channel: str, failure_type: str) -> None:
    [alert] = world.stack.alerts()
    assert [(d.status, d.failure_type) for d in alert.deliveries if d.channel_id == channel] == [
        ("failed", failure_type)
    ]


@then("the only alert of the in-app list is cleared")
def the_only_alert_is_cleared(world: World) -> None:
    [alert] = world.stack.alerts()
    assert alert.cleared_at is not None


@then(parsers.parse('the in-app list has 2 alerts of "{title}", 1 of them open'))
def two_alerts_one_open(world: World, title: str) -> None:
    alerts = world.stack.alerts()
    assert [a.title for a in alerts] == [title, title]
    assert sorted(a.cleared_at is None for a in alerts) == [False, True]


@then("the in-app list has these open alerts")
def open_alerts(world: World, datatable: list[list[str]]) -> None:
    header, *rows = datatable
    expected = [dict(zip(header, row, strict=True)) for row in rows]
    actual = [
        {"type": a.type, "subject": a.subject, "title": a.title} for a in world.stack.alerts() if a.cleared_at is None
    ]
    assert actual == [{key.strip(): value.strip() for key, value in row.items()} for row in expected]


@then(parsers.parse('the alert "{title}" is cleared'))
def alert_is_cleared(world: World, title: str) -> None:
    matching = [a for a in world.stack.alerts() if a.title == title]
    assert len(matching) == 1
    assert matching[0].cleared_at is not None


@then("the unseen alerts are none")
def no_unseen(world: World) -> None:
    assert world.stack.alerts(unseen_only=True) == ()


@then("the alert was seen at the instant it was marked")
def seen_instant(world: World) -> None:
    [alert] = world.stack.alerts()
    assert alert.seen_at == world.stack.clock.now()
