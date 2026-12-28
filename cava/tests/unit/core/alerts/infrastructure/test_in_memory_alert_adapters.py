import pytest

from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel
from tests.alerts_world import an_alert


def test_the_fake_channel_records_what_it_is_sent_and_has_a_default_id() -> None:
    channel = FakeAlertChannel()
    alert = an_alert()

    channel.send(alert)

    assert (channel.channel_id, channel.sent) == ("fake", [alert])


def test_a_failing_fake_raises_and_records_nothing() -> None:
    channel = FakeAlertChannel("windows", failure=OSError("x"))

    with pytest.raises(OSError, match="x"):
        channel.send(an_alert())

    assert channel.sent == []


def test_the_before_send_hook_runs_before_the_failure() -> None:
    seen: list[str] = []
    channel = FakeAlertChannel(failure=RuntimeError("x"), before_send=lambda alert: seen.append(alert.subject))

    with pytest.raises(RuntimeError):
        channel.send(an_alert("kabum"))

    assert seen == ["kabum"]
