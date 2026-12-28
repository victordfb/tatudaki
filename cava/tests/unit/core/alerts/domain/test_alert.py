from dataclasses import FrozenInstanceError
from uuid import UUID

import pytest

from cava.core.alerts.domain.alert import Alert, AlertId, AlertType, normalized_subject, parse_alert_type
from cava.core.alerts.domain.alert_delivery import AlertDelivery, DeliveryStatus
from cava.core.shared_kernel.result import Err, Ok
from tests.alerts_world import LATER, NOW, an_alert


def test_a_raised_alert_is_open_and_unseen_with_a_uuid7_id() -> None:
    alert = an_alert(payload={"source": "pichau", "count": 3, "flag": True, "none": None})

    assert (alert.seen_at, alert.cleared_at, alert.is_open, alert.raised_at) == (None, None, True, NOW)
    assert isinstance(alert.alert_id.value, UUID)
    assert alert.alert_id.value.version == 7
    assert alert.payload == {"source": "pichau", "count": 3, "flag": True, "none": None}


def test_two_new_alerts_have_different_ids() -> None:
    assert AlertId.new() != AlertId.new()


def test_the_subject_and_the_title_are_trimmed() -> None:
    alert = an_alert(subject="  pichau ", title="  Connector stopped working: Pichau ")

    assert (alert.subject, alert.title) == ("pichau", "Connector stopped working: Pichau")


@pytest.mark.parametrize("subject", ["", "   ", "\t\n"])
def test_a_blank_subject_is_refused(subject: str) -> None:
    result = Alert.raised(AlertType.CONNECTOR_FAILING, subject, "title", {}, NOW)

    assert isinstance(result, Err)
    assert "subject" in result.error


def test_a_blank_title_is_refused() -> None:
    result = Alert.raised(AlertType.CONNECTOR_FAILING, "pichau", "  ", {}, NOW)

    assert isinstance(result, Err)
    assert "title" in result.error


@pytest.mark.parametrize("value", [1.5, [1], {"a": 1}, object(), b"x"])
def test_a_payload_value_that_is_not_text_number_boolean_or_empty_is_refused(value: object) -> None:
    result = Alert.raised(AlertType.CONNECTOR_FAILING, "pichau", "title", {"key": value}, NOW)  # type: ignore[dict-item]

    assert isinstance(result, Err)
    assert "key" in result.error


def test_the_payload_is_copied_so_later_changes_to_the_source_do_not_reach_the_alert() -> None:
    payload: dict[str, str | int | bool | None] = {"source": "pichau"}
    result = Alert.raised(AlertType.CONNECTOR_FAILING, "pichau", "title", payload, NOW)
    payload["source"] = "other"

    assert isinstance(result, Ok)
    assert result.value.payload == {"source": "pichau"}


def test_seen_sets_the_instant_once_and_keeps_the_first() -> None:
    alert = an_alert()

    first = alert.seen(NOW)
    second = first.seen(LATER)

    assert first.seen_at == NOW
    assert second is first
    assert alert.seen_at is None  # frozen: the original is unchanged


def test_cleared_closes_the_alert_once_and_keeps_the_first_instant() -> None:
    alert = an_alert()

    first = alert.cleared(NOW)
    second = first.cleared(LATER)

    assert (first.cleared_at, first.is_open) == (NOW, False)
    assert second is first
    assert alert.is_open


def test_an_alert_is_immutable() -> None:
    alert = an_alert()

    with pytest.raises(FrozenInstanceError):
        alert.title = "other"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("connector_failing", AlertType.CONNECTOR_FAILING),
        ("connector_blocked", AlertType.CONNECTOR_BLOCKED),
        ("price_target", None),
        ("", None),
        ("CONNECTOR_FAILING", None),
    ],
)
def test_only_the_two_connector_types_are_known(text: str, expected: AlertType | None) -> None:
    assert parse_alert_type(text) == expected


def test_normalized_subject_trims() -> None:
    assert normalized_subject("  mercado-livre\n") == "mercado-livre"


def test_a_delivery_keeps_the_exception_type_only() -> None:
    delivery = AlertDelivery(AlertId.new(), "windows", DeliveryStatus.FAILED, "OSError", NOW)

    assert (delivery.status.value, delivery.failure_type) == ("failed", "OSError")
    assert DeliveryStatus("sent") is DeliveryStatus.SENT
