from cava.core.alerts.domain.alert import AlertType

CONNECTOR_ALERT_TYPES = (AlertType.CONNECTOR_FAILING, AlertType.CONNECTOR_BLOCKED)


def wanted_connector_alert(health: str | None) -> AlertType | None:
    """The alert a source's health calls for; healthy and never-read sources call for none."""
    match health:
        case "failing":
            return AlertType.CONNECTOR_FAILING
        case "blocked":
            return AlertType.CONNECTOR_BLOCKED
        case _:
            return None


def failing_title(source_name: str) -> str:
    return f"Connector stopped working: {source_name}"


def blocked_title(source_name: str) -> str:
    return f"{source_name} needs a human check"
