import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import pytest

from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.discounts.application.commands.set_cashback_enabled import CashbackSwitched, SetCashbackEnabled
from cava.core.discounts.application.commands.verify_coupon import CouponNotFound, VerifyCoupon
from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
from cava.core.discounts.application.queries.list_coupons import ListCoupons
from cava.core.shared_kernel.result import Err
from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.coupons_view_model import CouponsViewModel
from cava.desktop.messages import UNEXPECTED_ERROR
from tests.desktop_review_world import ManualDispatcher, a_coupon, a_rule, a_source
from tests.desktop_world import FakeMediator

SOURCES = (a_source("kabum", "Kabum"),)
COUPON_ID = uuid4()


@dataclass(frozen=True)
class Kind:
    name: str
    list_request: type
    action_request: type
    make_vm: Callable[[FakeMediator, ManualDispatcher], Any]
    row: Callable[[str], object]
    do_action: Callable[[Any], None]
    ok_reply: object
    ok_message: str
    err_reply: object
    err_message: str
    labels: Callable[[Any], list[str]]


COUPONS = Kind(
    "coupons",
    ListCoupons,
    VerifyCoupon,
    lambda mediator, dispatcher: CouponsViewModel(mediator, dispatcher, "victor"),
    lambda label: a_coupon(label),
    lambda vm: vm.verify(COUPON_ID),
    object(),
    "Cupom verificado: vale por 7 dias.",
    Err(CouponNotFound(COUPON_ID)),
    "O cupom não foi encontrado.",
    lambda vm: [row.code for row in vm.rows],
)
CASHBACK = Kind(
    "cashback",
    ListCashbackRules,
    SetCashbackEnabled,
    lambda mediator, dispatcher: CashbackViewModel(mediator, dispatcher),
    lambda label: a_rule(provider=label),
    lambda vm: vm.set_enabled("Méliuz", False),
    CashbackSwitched("Méliuz", False, True),
    "Méliuz desligado.",
    RuntimeError("boom"),
    UNEXPECTED_ERROR,
    lambda vm: [row.provider for row in vm.rows],
)
KINDS = [pytest.param(COUPONS, id="coupons"), pytest.param(CASHBACK, id="cashback")]


def build(kind: Kind, *lists: object, action: object | None = None) -> tuple[Any, FakeMediator, ManualDispatcher]:
    mediator = FakeMediator().reply(kind.list_request, *lists).reply(ListSourcesHealth, SOURCES)
    mediator.reply(kind.action_request, kind.ok_reply if action is None else action)
    dispatcher = ManualDispatcher()
    return kind.make_vm(mediator, dispatcher), mediator, dispatcher


@pytest.mark.parametrize("kind", KINDS)
def test_a_superseded_action_still_shows_its_message_but_not_its_stale_rows(kind: Kind) -> None:
    view_model, _, dispatcher = build(kind, (kind.row("NEW"),), (kind.row("OLD"),))

    kind.do_action(view_model)
    view_model.refresh()
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert view_model.message == kind.ok_message
    assert view_model.error is None
    assert kind.labels(view_model) == ["NEW"]
    assert view_model.state == "ready"


@pytest.mark.parametrize("kind", KINDS)
def test_a_superseded_failing_action_still_shows_its_error_and_the_state_stays_latest(kind: Kind) -> None:
    view_model, _, dispatcher = build(kind, (kind.row("NEW"),), (kind.row("OLD"),), action=kind.err_reply)

    kind.do_action(view_model)
    view_model.refresh()
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert view_model.error == kind.err_message
    assert view_model.message is None
    assert kind.labels(view_model) == ["NEW"]
    assert view_model.state == "ready"


@pytest.mark.parametrize("kind", KINDS)
def test_a_stale_read_error_is_never_delivered(kind: Kind) -> None:
    view_model, _, dispatcher = build(kind, (kind.row("NEW"),), RuntimeError("late"))

    kind.do_action(view_model)
    view_model.refresh()
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert view_model.message == kind.ok_message
    assert view_model.error is None
    assert view_model.state == "ready"
    assert kind.labels(view_model) == ["NEW"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_stale_read_error_of_a_plain_refresh_is_not_shown(kind: Kind) -> None:
    view_model, _, dispatcher = build(kind, (kind.row("NEW"),), RuntimeError("late"))

    view_model.refresh()
    view_model.refresh()
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert view_model.error is None
    assert view_model.message is None
    assert view_model.state == "ready"
    assert kind.labels(view_model) == ["NEW"]


@pytest.mark.parametrize("kind", KINDS)
def test_with_two_actions_back_to_back_the_latest_generations_rows_win(kind: Kind) -> None:
    view_model, _, dispatcher = build(kind, (kind.row("NEW"),), (kind.row("OLD"),))

    kind.do_action(view_model)
    kind.do_action(view_model)
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert kind.labels(view_model) == ["NEW"]
    assert view_model.message == kind.ok_message
    assert view_model.state == "ready"


@pytest.mark.parametrize("kind", KINDS)
def test_two_works_in_threads_never_overlap(kind: Kind) -> None:
    view_model, _, _ = build(kind, ())
    guard = threading.Lock()
    inside = 0
    peak = 0
    first_in = threading.Event()
    release = threading.Event()

    def action() -> str:
        nonlocal inside, peak
        with guard:
            inside += 1
            peak = max(peak, inside)
        first_in.set()
        release.wait(timeout=0.3)
        with guard:
            inside -= 1
        return "done"

    threads = [threading.Thread(target=view_model._work, args=(action,)) for _ in range(2)]
    threads[0].start()
    assert first_in.wait(timeout=5)
    threads[1].start()
    release.wait(timeout=0.3)
    release.set()
    for thread in threads:
        thread.join(timeout=10)

    assert peak == 1
    assert not any(thread.is_alive() for thread in threads)
