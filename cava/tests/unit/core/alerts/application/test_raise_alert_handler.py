import logging
import subprocess

import pytest

from cava.core.alerts.application.commands.clear_alert import AlertCleared, ClearAlert
from cava.core.alerts.application.commands.raise_alert import AlertRaised, ChannelOutcome, InvalidAlert, RaiseAlert
from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.ports.alert_channel import AlertChannelFailure, AlertChannelUnavailable
from cava.core.alerts.domain.alert import Alert, AlertId, AlertType
from cava.core.alerts.domain.alert_delivery import AlertDelivery, DeliveryStatus
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel, InMemoryAlertRepository
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Err, Ok, Result
from tests.alerts_world import LATER, NOW, a_raise


class RecordingRepository(InMemoryAlertRepository):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[str] = []

    def add_if_none_open(self, alert: Alert) -> bool:
        self.calls.append("add")
        return super().add_if_none_open(alert)

    def record_delivery(self, delivery: AlertDelivery) -> None:
        self.calls.append("record")
        super().record_delivery(delivery)


class BrokenDeliveries(InMemoryAlertRepository):
    def record_delivery(self, delivery: AlertDelivery) -> None:
        raise RuntimeError("database is locked")


class BrokenStore(InMemoryAlertRepository):
    def add_if_none_open(self, alert: Alert) -> bool:
        raise RuntimeError("disk full")


def raised(result: Result[AlertRaised, InvalidAlert]) -> AlertRaised:
    assert isinstance(result, Ok), result
    return result.value


def test_a_new_alert_is_stored_and_sent_to_every_channel() -> None:
    repository, first, second = InMemoryAlertRepository(), FakeAlertChannel("one"), FakeAlertChannel("two")
    handler = RaiseAlertHandler(repository, [first, second], FakeClock(NOW))

    result = raised(handler.handle(a_raise()))

    assert result.outcome == "raised"
    assert result.alert_id is not None
    assert result.deliveries == (ChannelOutcome("one", "sent", None), ChannelOutcome("two", "sent", None))
    stored = repository.get(AlertId(result.alert_id))
    assert stored is not None
    assert (stored.type, stored.subject, stored.raised_at) == (AlertType.CONNECTOR_FAILING, "pichau", NOW)
    assert first.sent == [stored]
    assert second.sent == [stored]
    deliveries = repository.deliveries_of((stored.alert_id,))
    assert [(d.channel_id, d.status, d.failure_type, d.attempted_at) for d in deliveries] == [
        ("one", DeliveryStatus.SENT, None, NOW),
        ("two", DeliveryStatus.SENT, None, NOW),
    ]


def test_without_channels_the_alert_is_only_stored() -> None:
    repository = InMemoryAlertRepository()

    result = raised(RaiseAlertHandler(repository, [], FakeClock(NOW)).handle(a_raise()))

    assert (result.outcome, result.deliveries) == ("raised", ())
    assert len(repository.list_recent(False, 10)) == 1


def test_the_same_open_alert_twice_is_suppressed_and_sent_once() -> None:
    repository, channel = InMemoryAlertRepository(), FakeAlertChannel()
    handler = RaiseAlertHandler(repository, [channel], FakeClock(NOW))

    first = raised(handler.handle(a_raise()))
    second = raised(handler.handle(a_raise()))

    assert (first.outcome, second.outcome) == ("raised", "suppressed")
    assert (second.alert_id, second.deliveries) == (None, ())
    assert len(repository.list_recent(False, 10)) == 1
    assert len(channel.sent) == 1


def test_the_subject_is_compared_trimmed_for_deduplication() -> None:
    repository = InMemoryAlertRepository()
    handler = RaiseAlertHandler(repository, [], FakeClock(NOW))

    handler.handle(a_raise("pichau"))
    again = raised(handler.handle(a_raise("  pichau ")))

    assert again.outcome == "suppressed"


def test_after_clearing_the_same_alert_is_raised_again_as_a_new_one() -> None:
    clock = FakeClock(NOW)
    repository, channel = InMemoryAlertRepository(), FakeAlertChannel()
    raise_handler, clear_handler = RaiseAlertHandler(repository, [channel], clock), ClearAlertHandler(repository, clock)
    first = raised(raise_handler.handle(a_raise()))

    cleared = clear_handler.handle(ClearAlert("connector_failing", "pichau"))
    clock.set(LATER)
    second = raised(raise_handler.handle(a_raise()))

    assert cleared == Ok(AlertCleared(True))
    assert second.outcome == "raised"
    assert second.alert_id != first.alert_id
    assert len(channel.sent) == 2
    stored = repository.list_recent(False, 10)
    assert [(a.alert_id.value, a.cleared_at) for a in stored] == [(second.alert_id, None), (first.alert_id, NOW)]


def test_another_subject_or_another_type_is_independent() -> None:
    repository, channel = InMemoryAlertRepository(), FakeAlertChannel()
    handler = RaiseAlertHandler(repository, [channel], FakeClock(NOW))

    results = [
        raised(handler.handle(a_raise("pichau"))),
        raised(handler.handle(a_raise("kabum"))),
        raised(handler.handle(a_raise("pichau", "connector_blocked", "Pichau needs a human check"))),
    ]

    assert [r.outcome for r in results] == ["raised", "raised", "raised"]
    assert len(channel.sent) == 3


def test_the_alert_is_stored_before_the_first_channel_is_asked() -> None:
    repository = RecordingRepository()
    seen_in_store: list[bool] = []

    def inspect(alert: Alert) -> None:
        repository.calls.append("send")
        seen_in_store.append(repository.get(alert.alert_id) == alert)

    channel = FakeAlertChannel(before_send=inspect)

    RaiseAlertHandler(repository, [channel], FakeClock(NOW)).handle(a_raise())

    assert repository.calls == ["add", "send", "record"]
    assert seen_in_store == [True]


def test_a_suppressed_alert_does_not_touch_the_channels_or_the_deliveries() -> None:
    repository = RecordingRepository()
    channel = FakeAlertChannel()
    handler = RaiseAlertHandler(repository, [channel], FakeClock(NOW))
    handler.handle(a_raise())
    repository.calls.clear()

    handler.handle(a_raise())

    assert repository.calls == ["add"]


@pytest.mark.parametrize(
    "failure",
    [
        RuntimeError("secret toast text and C:\\path"),
        AlertChannelFailure("powershell exited with 1"),
        AlertChannelUnavailable("not Windows"),
        subprocess.TimeoutExpired("powershell.exe", 10),
        OSError("no powershell"),
    ],
)
def test_a_channel_that_raises_never_stops_the_alert_the_other_channels_or_the_result(
    failure: Exception, caplog: pytest.LogCaptureFixture
) -> None:
    repository = InMemoryAlertRepository()
    broken, healthy = FakeAlertChannel("windows", failure=failure), FakeAlertChannel("other")
    handler = RaiseAlertHandler(repository, [broken, healthy], FakeClock(NOW))

    with caplog.at_level(logging.ERROR):
        result = raised(handler.handle(a_raise()))

    assert result.outcome == "raised"
    assert result.deliveries == (
        ChannelOutcome("windows", "failed", type(failure).__name__),
        ChannelOutcome("other", "sent", None),
    )
    assert len(healthy.sent) == 1
    [stored] = repository.list_recent(False, 10)
    delivery = {d.channel_id: d for d in repository.deliveries_of((stored.alert_id,))}
    assert (delivery["windows"].status, delivery["windows"].failure_type) == (
        DeliveryStatus.FAILED,
        type(failure).__name__,
    )
    assert delivery["windows"].failure_type is not None
    assert "secret" not in delivery["windows"].failure_type
    assert any("windows" in record.getMessage() for record in caplog.records)


def test_a_channel_that_raises_does_not_prevent_the_next_alert_from_being_sent_to_it() -> None:
    repository = InMemoryAlertRepository()
    channel = FakeAlertChannel(failure=RuntimeError("down"))
    handler = RaiseAlertHandler(repository, [channel], FakeClock(NOW))
    handler.handle(a_raise("pichau"))
    channel.failure = None

    handler.handle(a_raise("kabum"))

    assert [a.subject for a in channel.sent] == ["kabum"]


def test_a_delivery_that_cannot_be_recorded_is_logged_and_ignored(caplog: pytest.LogCaptureFixture) -> None:
    repository, channel = BrokenDeliveries(), FakeAlertChannel()
    handler = RaiseAlertHandler(repository, [channel], FakeClock(NOW))

    with caplog.at_level(logging.ERROR):
        result = raised(handler.handle(a_raise()))

    assert result.outcome == "raised"
    assert result.deliveries == (ChannelOutcome("fake", "sent", None),)
    assert len(channel.sent) == 1
    assert caplog.records


def test_a_repository_error_while_storing_propagates_and_nothing_is_sent() -> None:
    channel = FakeAlertChannel()
    handler = RaiseAlertHandler(BrokenStore(), [channel], FakeClock(NOW))

    with pytest.raises(RuntimeError, match="disk full"):
        handler.handle(a_raise())

    assert channel.sent == []


@pytest.mark.parametrize("alert_type", ["", "price_target", "CONNECTOR_FAILING"])
def test_an_unknown_type_is_invalid_and_nothing_is_stored_or_sent(alert_type: str) -> None:
    repository, channel = InMemoryAlertRepository(), FakeAlertChannel()
    handler = RaiseAlertHandler(repository, [channel], FakeClock(NOW))

    result = handler.handle(RaiseAlert(alert_type, "pichau", "title", {}))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidAlert)
    assert "type" in result.error.message
    assert repository.list_recent(False, 10) == ()
    assert channel.sent == []


@pytest.mark.parametrize("subject", ["", "   "])
def test_a_blank_subject_is_invalid(subject: str) -> None:
    repository, channel = InMemoryAlertRepository(), FakeAlertChannel()

    result = RaiseAlertHandler(repository, [channel], FakeClock(NOW)).handle(
        RaiseAlert("connector_failing", subject, "title", {})
    )

    assert isinstance(result, Err)
    assert "subject" in result.error.message
    assert repository.list_recent(False, 10) == ()
    assert channel.sent == []


def test_a_blank_title_and_a_bad_payload_are_invalid() -> None:
    handler = RaiseAlertHandler(InMemoryAlertRepository(), [], FakeClock(NOW))

    blank_title = handler.handle(RaiseAlert("connector_failing", "pichau", " ", {}))
    bad_payload = handler.handle(RaiseAlert("connector_failing", "pichau", "t", {"x": 1.5}))  # type: ignore[dict-item]

    assert isinstance(blank_title, Err)
    assert isinstance(bad_payload, Err)
    assert isinstance(blank_title.error, InvalidAlert)
    assert isinstance(bad_payload.error, InvalidAlert)


def test_the_invalid_alert_message_lists_the_problems() -> None:
    assert InvalidAlert(("a", "b")).message == "invalid alert: a; b"


def test_clearing_an_alert_that_is_not_open_says_so() -> None:
    handler = ClearAlertHandler(InMemoryAlertRepository(), FakeClock(NOW))

    assert handler.handle(ClearAlert("connector_failing", "pichau")) == Ok(AlertCleared(False))


def test_clearing_twice_clears_once() -> None:
    clock = FakeClock(NOW)
    repository = InMemoryAlertRepository()
    RaiseAlertHandler(repository, [], clock).handle(a_raise())
    clear = ClearAlertHandler(repository, clock)

    assert clear.handle(ClearAlert("connector_failing", "pichau")) == Ok(AlertCleared(True))
    assert clear.handle(ClearAlert("connector_failing", "pichau")) == Ok(AlertCleared(False))


def test_clearing_one_type_leaves_the_other_open() -> None:
    clock = FakeClock(NOW)
    repository = InMemoryAlertRepository()
    raise_handler = RaiseAlertHandler(repository, [], clock)
    raise_handler.handle(a_raise())
    raise_handler.handle(a_raise("pichau", "connector_blocked", "Pichau needs a human check"))

    ClearAlertHandler(repository, clock).handle(ClearAlert("connector_blocked", " pichau "))

    open_types = {a.type for a in repository.list_recent(False, 10) if a.is_open}
    assert open_types == {AlertType.CONNECTOR_FAILING}


def test_clearing_stamps_the_clock_instant() -> None:
    clock = FakeClock(NOW)
    repository = InMemoryAlertRepository()
    RaiseAlertHandler(repository, [], clock).handle(a_raise())
    clock.set(LATER)

    ClearAlertHandler(repository, clock).handle(ClearAlert("connector_failing", "pichau"))

    [alert] = repository.list_recent(False, 10)
    assert alert.cleared_at == LATER


@pytest.mark.parametrize(("alert_type", "subject"), [("nope", "pichau"), ("connector_failing", " ")])
def test_clearing_with_an_unknown_type_or_blank_subject_is_invalid(alert_type: str, subject: str) -> None:
    result = ClearAlertHandler(InMemoryAlertRepository(), FakeClock(NOW)).handle(ClearAlert(alert_type, subject))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidAlert)
