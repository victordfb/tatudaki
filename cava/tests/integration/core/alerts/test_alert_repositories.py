"""One contract for the in-memory and the SQLite alert repository."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text

from cava.app.database import create_database_engine, upgrade_database
from cava.core.alerts.application.ports.alert_repository import AlertRepository
from cava.core.alerts.domain.alert import AlertId, AlertType
from cava.core.alerts.domain.alert_delivery import AlertDelivery, DeliveryStatus
from cava.core.alerts.infrastructure.in_memory import InMemoryAlertRepository
from cava.core.alerts.infrastructure.persistence.sqlite_alert_repository import SqliteAlertRepository
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from tests.alerts_world import LATER, NOW, an_alert

type Factory = Callable[[Path], AlertRepository]


def in_memory(_: Path) -> AlertRepository:
    return InMemoryAlertRepository()


def sqlite(folder: Path) -> AlertRepository:
    engine = create_database_engine(folder / "cava.db")
    upgrade_database(engine)
    return SqliteAlertRepository(engine)


@pytest.fixture(params=[in_memory, sqlite], ids=["in-memory", "sqlite"])
def repository(request: pytest.FixtureRequest, tmp_path: Path) -> AlertRepository:
    factory: Factory = request.param
    return factory(tmp_path)


def test_a_stored_alert_is_read_back_equal(repository: AlertRepository) -> None:
    alert = an_alert(payload={"source": "pichau", "n": 2, "ok": True, "none": None})

    assert repository.add_if_none_open(alert) is True

    assert repository.get(alert.alert_id) == alert


def test_an_unknown_alert_is_none(repository: AlertRepository) -> None:
    assert repository.get(AlertId.new()) is None


def test_a_second_open_alert_of_the_same_type_and_subject_is_refused_and_not_stored(
    repository: AlertRepository,
) -> None:
    first, second = an_alert(), an_alert(title="other title")

    assert repository.add_if_none_open(first) is True
    assert repository.add_if_none_open(second) is False

    assert repository.get(second.alert_id) is None
    assert repository.list_recent(False, 10) == (first,)


def test_another_subject_or_type_is_stored(repository: AlertRepository) -> None:
    assert repository.add_if_none_open(an_alert("pichau")) is True
    assert repository.add_if_none_open(an_alert("kabum")) is True
    assert repository.add_if_none_open(an_alert("pichau", AlertType.CONNECTOR_BLOCKED, "blocked")) is True
    assert len(repository.list_recent(False, 10)) == 3


def test_clear_open_closes_the_open_alert_and_a_new_one_can_follow(repository: AlertRepository) -> None:
    first = an_alert()
    repository.add_if_none_open(first)

    assert repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", LATER) is True
    again = an_alert(now=LATER)
    assert repository.add_if_none_open(again) is True

    stored_first = repository.get(first.alert_id)
    assert stored_first is not None
    assert stored_first.cleared_at == LATER
    assert repository.get(again.alert_id) == again
    assert repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", LATER + timedelta(hours=1)) is True
    assert repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", LATER + timedelta(hours=2)) is False


def test_clear_open_without_an_open_alert_is_false_and_other_alerts_are_untouched(repository: AlertRepository) -> None:
    other = an_alert("kabum")
    repository.add_if_none_open(other)

    assert repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", LATER) is False
    assert repository.clear_open(AlertType.CONNECTOR_BLOCKED, "kabum", LATER) is False

    assert repository.get(other.alert_id) == other


def test_clearing_keeps_the_first_cleared_instant_of_an_alert(repository: AlertRepository) -> None:
    first = an_alert()
    repository.add_if_none_open(first)
    repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", NOW + timedelta(minutes=1))
    repository.add_if_none_open(an_alert(now=LATER))
    repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", LATER + timedelta(minutes=1))

    stored = repository.get(first.alert_id)
    assert stored is not None
    assert stored.cleared_at == NOW + timedelta(minutes=1)


def test_save_seen_sets_the_instant_once(repository: AlertRepository) -> None:
    alert = an_alert()
    repository.add_if_none_open(alert)

    repository.save_seen(alert.seen(NOW + timedelta(minutes=1)))
    repository.save_seen(alert.seen(NOW + timedelta(minutes=9)))

    stored = repository.get(alert.alert_id)
    assert stored is not None
    assert stored.seen_at == NOW + timedelta(minutes=1)


def test_list_recent_is_newest_first_then_by_id_descending(repository: AlertRepository) -> None:
    oldest = an_alert("a", now=NOW)
    middle_one, middle_two = an_alert("b", now=NOW + timedelta(hours=1)), an_alert("c", now=NOW + timedelta(hours=1))
    newest = an_alert("d", now=NOW + timedelta(hours=2))
    for alert in (middle_one, oldest, newest, middle_two):
        repository.add_if_none_open(alert)

    listed = repository.list_recent(False, 10)

    middle = sorted((middle_one, middle_two), key=lambda a: a.alert_id.value, reverse=True)
    assert listed == (newest, *middle, oldest)


def test_list_recent_filters_unseen_and_limits(repository: AlertRepository) -> None:
    alerts = [an_alert(subject, now=NOW + timedelta(minutes=minute)) for minute, subject in enumerate("abc")]
    for alert in alerts:
        repository.add_if_none_open(alert)
    repository.save_seen(alerts[2].seen(LATER))

    assert [a.subject for a in repository.list_recent(True, 10)] == ["b", "a"]
    assert [a.subject for a in repository.list_recent(False, 2)] == ["c", "b"]
    assert [a.subject for a in repository.list_recent(True, 1)] == ["b"]


def test_deliveries_are_recorded_per_alert_and_channel(repository: AlertRepository) -> None:
    first, second = an_alert("a"), an_alert("b")
    repository.add_if_none_open(first)
    repository.add_if_none_open(second)
    sent = AlertDelivery(first.alert_id, "windows", DeliveryStatus.SENT, None, NOW)
    failed = AlertDelivery(first.alert_id, "other", DeliveryStatus.FAILED, "OSError", LATER)
    elsewhere = AlertDelivery(second.alert_id, "windows", DeliveryStatus.SENT, None, NOW)
    for delivery in (sent, failed, elsewhere):
        repository.record_delivery(delivery)

    assert set(repository.deliveries_of((first.alert_id,))) == {sent, failed}
    assert set(repository.deliveries_of((first.alert_id, second.alert_id))) == {sent, failed, elsewhere}
    assert repository.deliveries_of(()) == ()
    assert repository.deliveries_of((AlertId.new(),)) == ()


def test_the_timestamps_keep_the_instant_whatever_the_zone_they_were_given_in(repository: AlertRepository) -> None:
    instant_utc = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
    alert = an_alert(now=instant_utc)

    repository.add_if_none_open(alert)

    stored = repository.get(alert.alert_id)
    assert stored is not None
    assert stored.raised_at == instant_utc
    assert stored.raised_at.utcoffset() is not None


class TestSqliteSpecifics:
    @pytest.fixture
    def engine(self, tmp_path: Path) -> Engine:
        engine = create_database_engine(tmp_path / "cava.db")
        upgrade_database(engine)
        return engine

    def test_instants_are_stored_as_utc_text_and_read_in_sao_paulo(self, engine: Engine) -> None:
        alert = an_alert(now=datetime(2026, 12, 28, 9, 0, tzinfo=BUSINESS_TIME_ZONE))
        SqliteAlertRepository(engine).add_if_none_open(alert)

        with engine.connect() as connection:
            stored = connection.execute(text("SELECT raised_at, seen_at, cleared_at FROM alerts")).one()
        read = SqliteAlertRepository(engine).get(alert.alert_id)

        assert stored.raised_at.startswith("2026-12-28T12:00:00")
        assert (stored.seen_at, stored.cleared_at) == (None, None)
        assert read is not None
        assert read.raised_at.tzinfo == BUSINESS_TIME_ZONE
        assert read.raised_at.hour == 9

    def test_the_open_alert_survives_a_restart_so_deduplication_does_too(self, tmp_path: Path) -> None:
        database = tmp_path / "cava.db"
        first_engine = create_database_engine(database)
        upgrade_database(first_engine)
        assert SqliteAlertRepository(first_engine).add_if_none_open(an_alert()) is True
        first_engine.dispose()

        second_engine = create_database_engine(database)
        upgrade_database(second_engine)
        repository = SqliteAlertRepository(second_engine)

        assert repository.add_if_none_open(an_alert(title="again")) is False
        assert len(repository.list_recent(False, 10)) == 1
        assert repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", LATER) is True
        assert repository.add_if_none_open(an_alert(now=LATER)) is True
        assert len(repository.list_recent(False, 10)) == 2

    def test_a_failure_that_is_not_a_duplicate_is_not_swallowed(self, engine: Engine) -> None:
        repository = SqliteAlertRepository(engine)
        alert = an_alert()
        repository.add_if_none_open(alert)
        repository.clear_open(AlertType.CONNECTOR_FAILING, "pichau", LATER)

        from sqlalchemy.exc import IntegrityError

        with pytest.raises(IntegrityError):  # the same id twice is a bug, not a duplicate alert
            repository.add_if_none_open(alert)

    def test_a_delivery_of_an_unknown_alert_is_refused_by_the_foreign_key(self, engine: Engine) -> None:
        from sqlalchemy.exc import IntegrityError

        delivery = AlertDelivery(AlertId.new(), "windows", DeliveryStatus.SENT, None, NOW)

        with pytest.raises(IntegrityError):
            SqliteAlertRepository(engine).record_delivery(delivery)

    def test_a_second_delivery_of_the_same_channel_is_refused(self, engine: Engine) -> None:
        repository = SqliteAlertRepository(engine)
        alert = an_alert()
        repository.add_if_none_open(alert)
        repository.record_delivery(AlertDelivery(alert.alert_id, "windows", DeliveryStatus.SENT, None, NOW))

        from sqlalchemy.exc import IntegrityError

        with pytest.raises(IntegrityError):
            repository.record_delivery(AlertDelivery(alert.alert_id, "windows", DeliveryStatus.FAILED, "X", NOW))

    def test_an_alert_can_be_read_from_a_row_written_elsewhere(self, engine: Engine) -> None:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO alerts (id, type, subject, title, payload, raised_at) "
                    "VALUES ('0195e0f0-7b4c-7c3a-8b57-3d9a9b6c7d10', 'connector_blocked', 'kabum', 't', "
                    "'{\"reason\": \"human_check\"}', '2026-12-28T12:00:00+00:00')"
                )
            )

        [alert] = SqliteAlertRepository(engine).list_recent(False, 5)

        assert (alert.type, alert.subject, alert.payload) == (
            AlertType.CONNECTOR_BLOCKED,
            "kabum",
            {"reason": "human_check"},
        )
        assert alert.is_open
