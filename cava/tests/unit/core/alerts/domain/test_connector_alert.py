import pytest

from cava.core.alerts.domain.alert import AlertType
from cava.core.alerts.domain.connector_alert import (
    CONNECTOR_ALERT_TYPES,
    blocked_title,
    failing_title,
    wanted_connector_alert,
)


@pytest.mark.parametrize(
    ("health", "expected"),
    [
        ("failing", AlertType.CONNECTOR_FAILING),
        ("blocked", AlertType.CONNECTOR_BLOCKED),
        ("healthy", None),
        (None, None),
        ("unknown", None),
        ("", None),
    ],
)
def test_the_health_of_a_source_calls_for_at_most_one_alert(health: str | None, expected: AlertType | None) -> None:
    assert wanted_connector_alert(health) == expected


def test_the_titles_are_the_two_english_texts_of_the_rules() -> None:
    assert failing_title("Pichau") == "Connector stopped working: Pichau"
    assert blocked_title("Mercado Livre") == "Mercado Livre needs a human check"


def test_the_connector_alert_types_are_the_two_connector_types() -> None:
    assert set(CONNECTOR_ALERT_TYPES) == {AlertType.CONNECTOR_FAILING, AlertType.CONNECTOR_BLOCKED}
