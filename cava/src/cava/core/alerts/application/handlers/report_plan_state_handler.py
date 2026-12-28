import logging
from collections.abc import Mapping
from typing import Never

from cava.core.alerts.application.commands.clear_alert import ClearAlert
from cava.core.alerts.application.commands.raise_alert import PayloadValue, RaiseAlert
from cava.core.alerts.application.commands.report_plan_state import PlanStateReported, ReportPlanState
from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.domain.alert import AlertType
from cava.core.alerts.domain.plan_alert import (
    deadline_not_met_title,
    plan_incomplete_title,
    plan_ready_title,
    plan_version_subject,
    plan_version_title,
)
from cava.core.shared_kernel.result import Err, Ok, Result

_logger = logging.getLogger(__name__)


class ReportPlanStateHandler:
    def __init__(self, raise_alert: RaiseAlertHandler, clear_alert: ClearAlertHandler) -> None:
        self._raise_alert = raise_alert
        self._clear_alert = clear_alert

    def handle(self, request: ReportPlanState) -> Result[PlanStateReported, Never]:
        raised: list[str] = []
        cleared: list[str] = []
        list_id = str(request.shopping_list_id)
        name = request.shopping_list_name
        if request.event == "ready":
            self._raise(
                AlertType.PLAN_READY,
                list_id,
                plan_ready_title(name),
                {"shopping_list_id": list_id, "name": name},
                raised,
            )
        if request.event == "new_version":
            payload: Mapping[str, PayloadValue] = {
                "shopping_list_id": list_id,
                "name": name,
                "version": request.version,
                "previous_version": request.previous_version,
                "previous_real_total": request.previous_real_total,
                "real_total": request.real_total,
                "reasons": ",".join(request.reasons),
            }
            self._raise(
                AlertType.PLAN_VERSION,
                plan_version_subject(list_id, request.version),
                plan_version_title(name, request.version),
                payload,
                raised,
            )
        self._sync(
            AlertType.DEADLINE_NOT_MET,
            request.deadline_met is False,
            list_id,
            deadline_not_met_title(name),
            request.version,
            raised,
            cleared,
        )
        self._sync(
            AlertType.PLAN_INCOMPLETE,
            not request.is_complete,
            list_id,
            plan_incomplete_title(name),
            request.version,
            raised,
            cleared,
        )
        return Ok(PlanStateReported(tuple(raised), tuple(cleared)))

    def _sync(
        self,
        alert_type: AlertType,
        wanted: bool,
        list_id: str,
        title: str,
        version: int,
        raised: list[str],
        cleared: list[str],
    ) -> None:
        if wanted:
            self._raise(alert_type, list_id, title, {"shopping_list_id": list_id, "version": version}, raised)
        else:
            self._clear(alert_type, list_id, cleared)

    def _raise(
        self,
        alert_type: AlertType,
        subject: str,
        title: str,
        payload: Mapping[str, PayloadValue],
        raised: list[str],
    ) -> None:
        try:
            match self._raise_alert.handle(RaiseAlert(alert_type.value, subject, title, payload)):
                case Ok(result):
                    if result.outcome == "raised":
                        raised.append(alert_type.value)
                case Err(invalid):
                    _logger.error("Could not raise the %s alert for %s: %s", alert_type.value, subject, invalid.message)
        except Exception:
            _logger.exception("Could not raise the %s alert for %s", alert_type.value, subject)

    def _clear(self, alert_type: AlertType, subject: str, cleared: list[str]) -> None:
        try:
            match self._clear_alert.handle(ClearAlert(alert_type.value, subject)):
                case Ok(result):
                    if result.cleared:
                        cleared.append(alert_type.value)
                case Err(invalid):
                    _logger.error("Could not clear the %s alert for %s: %s", alert_type.value, subject, invalid.message)
        except Exception:
            _logger.exception("Could not clear the %s alert for %s", alert_type.value, subject)
