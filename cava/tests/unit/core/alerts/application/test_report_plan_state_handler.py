import logging
import uuid
from collections.abc import Sequence

import pytest

from cava.core.alerts.application.commands.clear_alert import ClearAlert
from cava.core.alerts.application.commands.raise_alert import RaiseAlert
from cava.core.alerts.application.commands.report_plan_state import PlanStateReported, ReportPlanState
from cava.core.alerts.application.handlers.clear_alert_handler import ClearAlertHandler
from cava.core.alerts.application.handlers.raise_alert_handler import RaiseAlertHandler
from cava.core.alerts.application.handlers.report_plan_state_handler import ReportPlanStateHandler
from cava.core.alerts.domain.alert import Alert, AlertType
from cava.core.alerts.domain.plan_alert import (
    deadline_not_met_title,
    plan_incomplete_title,
    plan_ready_title,
    plan_version_subject,
    plan_version_title,
)
from cava.core.alerts.infrastructure.in_memory import FakeAlertChannel, InMemoryAlertRepository
from cava.core.shared_kernel.clock import FakeClock
from cava.core.shared_kernel.result import Ok
from tests.alerts_world import NOW

LIST_ID = uuid.UUID("01900000-0000-7000-8000-000000000001")
LIST = str(LIST_ID)


class Stack:
    def __init__(self, repository: InMemoryAlertRepository | None = None) -> None:
        self.repository = repository or InMemoryAlertRepository()
        self.channel = FakeAlertChannel("windows")
        clock = FakeClock(NOW)
        self.handler = ReportPlanStateHandler(
            RaiseAlertHandler(self.repository, [self.channel], clock), ClearAlertHandler(self.repository, clock)
        )

    def report(self, event: str = "checked", **overrides: object) -> PlanStateReported:
        values: dict[str, object] = {
            "shopping_list_id": LIST_ID,
            "shopping_list_name": "Upgrade",
            "version": 1,
            "deadline_met": None,
            "is_complete": True,
            "event": event,
        }
        result = self.handler.handle(ReportPlanState(**{**values, **overrides}))  # type: ignore[arg-type]
        assert isinstance(result, Ok)
        return result.value

    def open_alerts(self) -> list[Alert]:
        return sorted(
            (alert for alert in self.repository.list_recent(False, 100) if alert.is_open),
            key=lambda alert: (alert.type.value, alert.subject),
        )

    def all_alerts(self) -> tuple[Alert, ...]:
        return self.repository.list_recent(False, 100)


def types_of(alerts: Sequence[Alert]) -> list[str]:
    return [alert.type.value for alert in alerts]


def test_the_four_alert_types_exist_beside_the_connector_ones() -> None:
    assert {member.value for member in AlertType} >= {
        "connector_failing",
        "connector_blocked",
        "plan_ready",
        "plan_version",
        "deadline_not_met",
        "plan_incomplete",
    }


def test_the_titles_and_the_version_subject() -> None:
    assert plan_ready_title("Upgrade") == "New plan ready: Upgrade"
    assert plan_version_title("Upgrade", 2) == "New plan version: Upgrade (v2)"
    assert deadline_not_met_title("Upgrade") == "Deadline not met: Upgrade"
    assert plan_incomplete_title("Upgrade") == "Plan incomplete: Upgrade"
    assert plan_version_subject(LIST, 3) == f"{LIST}/v3"


def test_ready_raises_plan_ready_for_the_list_and_nothing_else_for_a_plan_without_problems() -> None:
    stack = Stack()

    reported = stack.report("ready")

    assert reported == PlanStateReported(("plan_ready",), ())
    [alert] = stack.open_alerts()
    assert (alert.type, alert.subject, alert.title) == (AlertType.PLAN_READY, LIST, "New plan ready: Upgrade")
    assert alert.payload == {"shopping_list_id": LIST, "name": "Upgrade"}
    assert [sent.type for sent in stack.channel.sent] == [AlertType.PLAN_READY]


def test_marking_twice_raises_plan_ready_once_because_the_open_one_suppresses_the_second() -> None:
    stack = Stack()

    first, second = stack.report("ready"), stack.report("ready")

    assert first.raised == ("plan_ready",)
    assert second.raised == ()
    assert types_of(stack.all_alerts()) == ["plan_ready"]


def test_a_new_version_raises_plan_version_with_its_own_subject_title_and_payload() -> None:
    stack = Stack()

    reported = stack.report(
        "new_version",
        version=2,
        previous_version=1,
        previous_real_total="9800.00",
        real_total="9529.99",
        reasons=("total_changed",),
    )

    assert reported == PlanStateReported(("plan_version",), ())
    [alert] = stack.open_alerts()
    assert alert.type is AlertType.PLAN_VERSION
    assert alert.subject == f"{LIST}/v2"
    assert alert.title == "New plan version: Upgrade (v2)"
    assert alert.payload == {
        "shopping_list_id": LIST,
        "name": "Upgrade",
        "version": 2,
        "previous_version": 1,
        "previous_real_total": "9800.00",
        "real_total": "9529.99",
        "reasons": "total_changed",
    }


def test_reasons_are_comma_separated_codes_in_the_given_order() -> None:
    stack = Stack()

    stack.report("new_version", version=2, previous_version=1, reasons=("total_changed", "offer_invalidated"))

    [alert] = stack.open_alerts()
    assert alert.payload["reasons"] == "total_changed,offer_invalidated"


def test_each_version_is_its_own_alert_so_a_later_version_is_not_suppressed_by_an_open_earlier_one() -> None:
    stack = Stack()

    first = stack.report("new_version", version=2, previous_version=1, reasons=("total_changed",))
    second = stack.report("new_version", version=3, previous_version=2, reasons=("total_changed",))

    assert (first.raised, second.raised) == (("plan_version",), ("plan_version",))
    assert [alert.subject for alert in stack.open_alerts()] == [f"{LIST}/v2", f"{LIST}/v3"]


def test_the_same_version_reported_twice_is_suppressed() -> None:
    stack = Stack()

    stack.report("new_version", version=2, previous_version=1, reasons=("total_changed",))
    again = stack.report("new_version", version=2, previous_version=1, reasons=("total_changed",))

    assert again.raised == ()


def test_a_plan_that_misses_its_deadline_raises_deadline_not_met_for_the_list() -> None:
    stack = Stack()

    reported = stack.report("checked", deadline_met=False, version=4)

    assert reported == PlanStateReported(("deadline_not_met",), ())
    [alert] = stack.open_alerts()
    assert (alert.subject, alert.title) == (LIST, "Deadline not met: Upgrade")
    assert alert.payload == {"shopping_list_id": LIST, "version": 4}


@pytest.mark.parametrize("deadline_met", [True, None])
def test_a_plan_that_meets_or_has_no_deadline_clears_deadline_not_met(deadline_met: bool | None) -> None:
    stack = Stack()
    stack.report("checked", deadline_met=False)

    reported = stack.report("checked", deadline_met=deadline_met)

    assert reported == PlanStateReported((), ("deadline_not_met",))
    assert stack.open_alerts() == []


def test_a_plan_that_stays_late_raises_nothing_again() -> None:
    stack = Stack()
    stack.report("checked", deadline_met=False)

    assert stack.report("checked", deadline_met=False) == PlanStateReported((), ())
    assert len(stack.all_alerts()) == 1


def test_an_incomplete_plan_raises_plan_incomplete_and_a_complete_one_clears_it() -> None:
    stack = Stack()

    raised = stack.report("checked", is_complete=False)
    still = stack.report("checked", is_complete=False)
    cleared = stack.report("checked", is_complete=True)

    assert raised == PlanStateReported(("plan_incomplete",), ())
    assert still == PlanStateReported((), ())
    assert cleared == PlanStateReported((), ("plan_incomplete",))
    [alert] = stack.all_alerts()
    assert (alert.type, alert.subject, alert.title) == (AlertType.PLAN_INCOMPLETE, LIST, "Plan incomplete: Upgrade")
    assert alert.is_open is False


def test_a_condition_can_be_raised_again_after_it_was_cleared() -> None:
    stack = Stack()
    stack.report("checked", is_complete=False)
    stack.report("checked", is_complete=True)

    again = stack.report("checked", is_complete=False)

    assert again.raised == ("plan_incomplete",)


def test_marking_a_list_with_a_late_incomplete_plan_raises_ready_and_both_conditions() -> None:
    stack = Stack()

    reported = stack.report("ready", deadline_met=False, is_complete=False)

    assert reported.raised == ("plan_ready", "deadline_not_met", "plan_incomplete")
    assert types_of(stack.open_alerts()) == ["deadline_not_met", "plan_incomplete", "plan_ready"]


def test_a_check_never_raises_plan_ready_or_plan_version() -> None:
    stack = Stack()

    assert stack.report("checked") == PlanStateReported((), ())
    assert stack.all_alerts() == ()


def test_the_conditions_of_one_list_do_not_touch_another_lists_alerts() -> None:
    stack = Stack()
    other = uuid.UUID("01900000-0000-7000-8000-000000000002")
    stack.report("checked", is_complete=False)
    stack.report("checked", is_complete=False, shopping_list_id=other, shopping_list_name="Other")

    stack.report("checked", is_complete=True)

    assert [alert.subject for alert in stack.open_alerts()] == [str(other)]


class RaisingRepository(InMemoryAlertRepository):
    def add_if_none_open(self, alert: Alert) -> bool:
        raise RuntimeError("disk full")


class ClearingRepository(InMemoryAlertRepository):
    def clear_open(self, type: AlertType, subject: str, at):  # type: ignore[no-untyped-def]
        raise RuntimeError("database is locked")


def test_a_failure_raising_one_alert_is_logged_with_its_traceback_and_never_reaches_the_caller(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stack = Stack(RaisingRepository())

    with caplog.at_level(logging.ERROR):
        reported = stack.report("ready", is_complete=False, deadline_met=False)

    assert reported == PlanStateReported((), ())
    errors = [record for record in caplog.records if record.levelno >= logging.ERROR]
    assert len(errors) == 3
    assert all(isinstance(record.exc_info, tuple) and record.exc_info[0] is RuntimeError for record in errors)


def test_a_failure_clearing_an_alert_is_logged_and_the_other_alert_is_still_synced(
    caplog: pytest.LogCaptureFixture,
) -> None:
    stack = Stack(ClearingRepository())

    with caplog.at_level(logging.ERROR):
        reported = stack.report("checked", is_complete=False)

    assert reported == PlanStateReported(("plan_incomplete",), ())
    assert len([record for record in caplog.records if record.levelno >= logging.ERROR]) == 1


def test_a_failing_channel_still_leaves_the_alert_raised() -> None:
    stack = Stack()
    stack.channel.failure = RuntimeError("toast broke")

    reported = stack.report("new_version", version=2, previous_version=1)

    assert reported.raised == ("plan_version",)


def test_the_commands_the_report_is_built_from_exist() -> None:
    assert RaiseAlert("plan_ready", LIST, "t", {}).type == "plan_ready"
    assert ClearAlert("deadline_not_met", LIST).type == "deadline_not_met"
