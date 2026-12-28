from datetime import timedelta
from uuid import UUID, uuid7

from cava.core.alerts.application.commands.mark_alert_seen import AlertSeen, MarkAlertSeen, UnknownAlert
from cava.core.alerts.application.handlers.list_alerts_handler import ListAlertsHandler
from cava.core.alerts.application.handlers.mark_alert_seen_handler import MarkAlertSeenHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.queries.list_alerts import AlertDeliveryView, AlertView, InvalidAlertQuery, ListAlerts
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel, InMemoryAlertRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE, FakeClock
from cava.core.shared_kernel.result import Err, Ok
from tests.alerts_world import LATER, NOW, a_raise


class Fixture:
    def __init__(self, *channels: FakeAlertChannel) -> None:
        self.clock = FakeClock(NOW)
        self.repository = InMemoryAlertRepository()
        self.raise_handler = RaiseAlertHandler(self.repository, channels, self.clock)
        self.list_handler = ListAlertsHandler(self.repository)
        self.mark_handler = MarkAlertSeenHandler(self.repository, self.clock)

    def raise_at(self, offset_minutes: int, subject: str) -> UUID:
        self.clock.set(NOW + timedelta(minutes=offset_minutes))
        result = self.raise_handler.handle(a_raise(subject))
        assert isinstance(result, Ok)
        assert result.value.alert_id is not None
        return result.value.alert_id

    def listed(self, *, unseen_only: bool = False, limit: int = 100) -> tuple[AlertView, ...]:
        result = self.list_handler.handle(ListAlerts(unseen_only=unseen_only, limit=limit))
        assert isinstance(result, Ok), result
        return result.value


def test_an_empty_store_lists_nothing() -> None:
    assert Fixture().listed() == ()


def test_alerts_come_newest_first() -> None:
    fixture = Fixture()
    for minutes, subject in ((0, "a"), (10, "b"), (5, "c")):
        fixture.raise_at(minutes, subject)

    assert [view.subject for view in fixture.listed()] == ["b", "c", "a"]


def test_alerts_raised_at_the_same_instant_are_ordered_by_id_descending() -> None:
    fixture = Fixture()
    ids = [fixture.raise_at(0, subject) for subject in ("a", "b", "c")]

    listed = fixture.listed()

    assert [view.alert_id for view in listed] == sorted(ids, reverse=True)


def test_the_limit_keeps_the_newest() -> None:
    fixture = Fixture()
    for minutes, subject in ((0, "a"), (10, "b"), (20, "c")):
        fixture.raise_at(minutes, subject)

    assert [view.subject for view in fixture.listed(limit=2)] == ["c", "b"]


def test_a_limit_below_one_is_an_error() -> None:
    result = Fixture().list_handler.handle(ListAlerts(limit=0))

    assert isinstance(result, Err)
    assert isinstance(result.error, InvalidAlertQuery)
    assert "limit" in result.error.message
    assert isinstance(Fixture().list_handler.handle(ListAlerts(limit=-3)), Err)


def test_unseen_only_leaves_out_the_seen_ones_and_the_default_lists_both() -> None:
    fixture = Fixture()
    first = fixture.raise_at(0, "a")
    fixture.raise_at(1, "b")
    fixture.mark_handler.handle(MarkAlertSeen(first))

    assert [v.subject for v in fixture.listed(unseen_only=True)] == ["b"]
    assert [v.subject for v in fixture.listed()] == ["b", "a"]


def test_a_view_carries_state_payload_and_deliveries_in_the_business_time_zone() -> None:
    ok, broken = FakeAlertChannel("a-channel"), FakeAlertChannel("windows", failure=OSError("boom"))
    fixture = Fixture(broken, ok)
    alert_id = fixture.raise_at(0, "pichau")
    fixture.mark_handler.handle(MarkAlertSeen(alert_id))

    [view] = fixture.listed()

    assert view.alert_id == alert_id
    assert (view.type, view.subject, view.title) == ("connector_failing", "pichau", "Connector stopped working: Pichau")
    assert view.payload == {"source": "pichau"}
    assert view.raised_at == NOW
    assert view.raised_at.tzinfo == BUSINESS_TIME_ZONE
    assert (view.seen_at, view.cleared_at) == (NOW, None)
    assert view.deliveries == (
        AlertDeliveryView("a-channel", "sent", None, NOW),
        AlertDeliveryView("windows", "failed", "OSError", NOW),
    )


def test_a_cleared_alert_shows_its_cleared_instant() -> None:
    from cava.core.alerts.application.commands.clear_alert import ClearAlert
    from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler

    fixture = Fixture()
    fixture.raise_at(0, "pichau")
    fixture.clock.set(LATER)
    ClearAlertHandler(fixture.repository, fixture.clock).handle(ClearAlert("connector_failing", "pichau"))

    [view] = fixture.listed()

    assert view.cleared_at == LATER


def test_marking_seen_sets_the_instant_once_and_a_second_call_keeps_the_first() -> None:
    fixture = Fixture()
    alert_id = fixture.raise_at(0, "pichau")

    fixture.clock.set(NOW + timedelta(hours=1))
    first = fixture.mark_handler.handle(MarkAlertSeen(alert_id))
    fixture.clock.set(NOW + timedelta(hours=2))
    second = fixture.mark_handler.handle(MarkAlertSeen(alert_id))

    expected = Ok(AlertSeen(alert_id, NOW + timedelta(hours=1)))
    assert first == expected
    assert second == expected
    assert fixture.listed()[0].seen_at == NOW + timedelta(hours=1)


def test_marking_an_unknown_alert_is_an_error() -> None:
    unknown = uuid7()

    result = Fixture().mark_handler.handle(MarkAlertSeen(unknown))

    assert result == Err(UnknownAlert(unknown))
    assert isinstance(result, Err)
    assert str(unknown) in result.error.message
