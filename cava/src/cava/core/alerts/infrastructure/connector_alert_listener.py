from cava.core.alerts.application.commands.reconcile_connector_alerts import ReconcileConnectorAlerts
from cava.core.alerts.application.handlers.reconcile_connector_alerts_handler import ReconcileConnectorAlertsHandler
from cava.core.monitoring.application.queries.monitoring_run_view import MonitoringRunView


class ConnectorAlertListener:
    """The `RunListener` of #30: every run that was not skipped can have changed a source's health."""

    def __init__(self, reconcile: ReconcileConnectorAlertsHandler) -> None:
        self._reconcile = reconcile

    def run_finished(self, run: MonitoringRunView) -> None:
        if run.status == "skipped":
            return
        self._reconcile.handle(ReconcileConnectorAlerts())
