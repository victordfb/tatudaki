import logging
from datetime import date
from pathlib import Path
from uuid import uuid4

import pytest

from cava.core.planning.application.commands.create_buy_plan import (
    BuyPlanCreated,
    CreateBuyPlan,
    InvalidShoppingList,
    MissingShippingFees,
    PlanningFailed,
    ShoppingListLine,
)
from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.planning.application.queries.read_shopping_list import (
    ReadShoppingList,
    ShoppingListRead,
    UnreadableShoppingList,
)
from cava.core.shared_kernel.messaging import NoHandlerRegistered
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import FIX_SETTINGS, UNEXPECTED_ERROR, UNREADABLE_FILE
from cava.desktop.shopping_list_view_model import ShoppingListViewModel
from tests.desktop_world import PLAN_ID, FakeMediator, Recorder, a_clock, a_plan

EIGHT_LINES = "\n".join(f"3; 789000000000{n}; ; ; ; ; no" for n in range(8))


def lines(count: int, quantity: int = 3) -> tuple[ShoppingListLine, ...]:
    return tuple(ShoppingListLine(f"Item {number}", quantity) for number in range(1, count + 1))


def created() -> BuyPlanCreated:
    zero = Money.zero()
    return BuyPlanCreated(PLAN_ID, uuid4(), zero, zero, zero, None, True, True)


def working_mediator(count: int = 8) -> FakeMediator:
    return (
        FakeMediator()
        .reply(ReadShoppingList, ShoppingListRead(lines(count)))
        .reply(CreateBuyPlan, created())
        .reply(GetPlan, a_plan())
    )


def view_model(mediator: FakeMediator, planning_enabled: bool = True) -> ShoppingListViewModel:
    return ShoppingListViewModel(mediator, ImmediateDispatcher(), a_clock(), planning_enabled)


def current_state(model: ShoppingListViewModel) -> str:
    return model.state


def test_planning_reads_creates_and_fetches_in_order() -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    model.text = EIGHT_LINES
    model.deadline_text = "15/01/2027"

    model.plan()

    assert mediator.sent_types() == [ReadShoppingList, CreateBuyPlan, GetPlan]
    read = mediator.sent_of(ReadShoppingList)[0]
    assert read.content == EIGHT_LINES
    create = mediator.sent_of(CreateBuyPlan)[0]
    assert len(create.lines) == 8
    assert all(line.quantity == 3 for line in create.lines)
    assert create.mode == "purchase"
    assert create.deadline == date(2027, 1, 15)
    assert mediator.sent_of(GetPlan)[0].buy_plan_id == PLAN_ID
    assert model.state == "plan_ready"
    assert model.message is None
    assert model.plan_view == a_plan()
    assert model.plan_screen is not None
    assert model.plan_screen.totals.pay_now == "R$ 18.432,10"


def test_an_empty_deadline_is_none() -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    model.plan()
    assert mediator.sent_of(CreateBuyPlan)[0].deadline is None


@pytest.mark.parametrize("text", ["31/02/2027", "2027-01-15", "15/01/27"])
def test_an_invalid_deadline_is_refused_and_nothing_is_sent(text: str) -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    model.deadline_text = text
    model.plan()
    assert mediator.sent == []
    assert model.state == "error"
    assert model.message == "Prazo inválido. Use dd/mm/aaaa."


def test_an_empty_name_gets_the_default_from_the_clock() -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    assert model.default_name() == "Lista 28/12/2026 14:30"
    model.plan()
    assert mediator.sent_of(CreateBuyPlan)[0].list_name == "Lista 28/12/2026 14:30"


def test_a_blank_name_gets_the_default_and_a_name_is_trimmed() -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    model.name = "   "
    model.plan()
    assert mediator.sent_of(CreateBuyPlan)[0].list_name == "Lista 28/12/2026 14:30"
    model.name = "  Meu upgrade  "
    model.plan()
    assert mediator.sent_of(CreateBuyPlan)[1].list_name == "Meu upgrade"


def test_include_stale_is_false_unless_checked() -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    model.plan()
    model.include_stale = True
    model.plan()
    flags = [request.include_stale for request in mediator.sent_of(CreateBuyPlan)]
    assert flags == [False, True]


def test_unreadable_list_shows_every_problem_and_creates_nothing() -> None:
    problems = ("linha 2: quantidade inválida", "linha 5: vazio")
    mediator = FakeMediator().reply(ReadShoppingList, Err(UnreadableShoppingList(problems)))
    model = view_model(mediator)
    model.text = "x"
    model.plan()
    assert mediator.sent_types() == [ReadShoppingList]
    assert model.state == "error"
    assert model.message is not None
    assert all(problem in model.message for problem in problems)


def test_invalid_shopping_list_message() -> None:
    mediator = working_mediator().reply(CreateBuyPlan, Err(InvalidShoppingList(("a", "b"))))
    model = view_model(mediator)
    model.plan()
    assert model.state == "error"
    assert model.message == "A lista é inválida: a; b"
    assert GetPlan not in mediator.sent_types()


def test_missing_shipping_fees_message() -> None:
    mediator = working_mediator().reply(CreateBuyPlan, Err(MissingShippingFees(("Kabum",))))
    model = view_model(mediator)
    model.plan()
    assert model.message == "Faltam fretes para: Kabum. Preencha o arquivo shipping-settings.json."


def test_planning_failed_message() -> None:
    mediator = working_mediator().reply(CreateBuyPlan, Err(PlanningFailed("sem solução")))
    model = view_model(mediator)
    model.plan()
    assert model.message == "Não foi possível planejar: sem solução"


def test_an_incomplete_plan_is_shown_not_an_error() -> None:
    mediator = working_mediator().reply(GetPlan, a_plan(is_complete=False))
    model = view_model(mediator)
    model.plan()
    assert model.state == "plan_ready"
    assert model.plan_screen is not None
    assert model.plan_screen.incomplete_banner is not None


def test_an_unexpected_exception_is_logged_and_shown_generically(caplog: pytest.LogCaptureFixture) -> None:
    mediator = working_mediator().reply(CreateBuyPlan, RuntimeError("boom"))
    model = view_model(mediator)
    with caplog.at_level(logging.ERROR, logger="cava.desktop"):
        model.plan()
    assert model.state == "error"
    assert model.message == UNEXPECTED_ERROR == "Ocorreu um erro inesperado. Veja o registro do aplicativo."
    assert any(record.exc_info and record.exc_info[0] is RuntimeError for record in caplog.records)
    assert "boom" not in (model.message or "")


def test_a_missing_handler_is_an_unexpected_error(caplog: pytest.LogCaptureFixture) -> None:
    mediator = FakeMediator()
    model = view_model(mediator)
    with caplog.at_level(logging.ERROR, logger="cava.desktop"):
        model.plan()
    assert model.state == "error"
    assert model.message == UNEXPECTED_ERROR
    assert any(isinstance(request, ReadShoppingList) for request in mediator.sent)
    assert any("ReadShoppingList" in record.getMessage() for record in caplog.records)


def test_state_is_planning_while_the_worker_runs_and_a_second_click_is_ignored() -> None:
    mediator = working_mediator()
    pending: list[tuple[object, object]] = []

    class DeferredDispatcher:
        def run_in_background(self, work, on_done) -> None:  # type: ignore[no-untyped-def]
            pending.append((work, on_done))

    model = ShoppingListViewModel(mediator, DeferredDispatcher(), a_clock())
    seen: list[str] = []
    model.add_listener(lambda: seen.append(model.state))

    model.plan()
    assert current_state(model) == "planning"
    model.plan()
    assert len(pending) == 1
    assert mediator.sent == []

    work, on_done = pending[0]
    on_done(work())  # type: ignore[operator]
    assert model.state == "plan_ready"
    assert seen == ["planning", "plan_ready"]
    assert mediator.sent_types() == [ReadShoppingList, CreateBuyPlan, GetPlan]


def test_planning_again_after_an_error_is_allowed() -> None:
    mediator = working_mediator().reply(CreateBuyPlan, Err(PlanningFailed("x")), created())
    model = view_model(mediator)
    model.plan()
    assert current_state(model) == "error"
    model.plan()
    assert current_state(model) == "plan_ready"
    assert model.message is None


def test_planning_disabled_asks_to_fix_the_settings() -> None:
    mediator = working_mediator()
    model = view_model(mediator, planning_enabled=False)
    model.plan()
    assert mediator.sent == []
    assert model.state == "error"
    assert model.message == FIX_SETTINGS == "Corrija o arquivo de configuração e reinicie o Cava."


def test_a_file_is_sent_as_bytes(tmp_path: Path) -> None:
    content = b"\xef\xbb\xbf3;7890000000001;;;;;no\r\n"
    path = tmp_path / "lista.csv"
    path.write_bytes(content)
    mediator = working_mediator(1)
    model = view_model(mediator)

    assert model.load_file(path) is True
    model.plan()

    assert mediator.sent_of(ReadShoppingList)[0].content == content


def test_setting_text_after_a_file_drops_the_file(tmp_path: Path) -> None:
    path = tmp_path / "lista.csv"
    path.write_bytes(b"3;1;;;;;no")
    mediator = working_mediator(1)
    model = view_model(mediator)
    model.load_file(path)
    model.text = "typed"
    model.plan()
    assert mediator.sent_of(ReadShoppingList)[0].content == "typed"


def test_loading_a_file_replaces_the_text(tmp_path: Path) -> None:
    path = tmp_path / "lista.csv"
    path.write_bytes(b"3;1;;;;;no")
    model = view_model(working_mediator(1))
    model.text = "old"
    model.load_file(path)
    assert model.text == ""


def test_an_unreadable_file_shows_a_message_and_sends_nothing(tmp_path: Path) -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    assert model.load_file(tmp_path / "missing.csv") is False
    assert model.state == "error"
    assert model.message == UNREADABLE_FILE == "Não foi possível ler o arquivo."
    assert mediator.sent == []


def test_a_directory_is_not_a_readable_file(tmp_path: Path) -> None:
    model = view_model(working_mediator())
    assert model.load_file(tmp_path) is False
    assert model.message == UNREADABLE_FILE


def test_listeners_hear_about_every_change() -> None:
    recorder = Recorder()
    model = view_model(working_mediator())
    model.add_listener(recorder)
    model.plan()
    assert len(recorder.calls) == 2


def test_no_handler_error_type_is_handled_like_any_error() -> None:
    mediator = FakeMediator().reply(ReadShoppingList, Err(NoHandlerRegistered(ReadShoppingList)))
    model = view_model(mediator)
    model.plan()
    assert model.message == UNEXPECTED_ERROR


def test_the_plan_screen_asks_nothing_but_the_three_requests() -> None:
    mediator = working_mediator()
    model = view_model(mediator)
    model.plan()
    assert set(mediator.sent_types()) == {ReadShoppingList, CreateBuyPlan, GetPlan}


CEP_NOTICE_TEXT = (
    "Preencha o CEP da oficina em Configurações para cotar o frete. "
    "Enquanto isso, valem a regra ou a estimativa de cada fonte."
)


def planning_model(mediator: FakeMediator, workshop_cep_missing: bool) -> ShoppingListViewModel:
    model = ShoppingListViewModel(mediator, ImmediateDispatcher(), a_clock(), True, workshop_cep_missing)
    model.text = EIGHT_LINES
    return model


def test_a_plan_made_without_the_workshop_cep_carries_the_notice() -> None:
    model = planning_model(working_mediator(), workshop_cep_missing=True)

    model.plan()

    assert model.state == "plan_ready"
    assert model.notice == CEP_NOTICE_TEXT


def test_a_plan_made_with_the_workshop_cep_has_no_notice() -> None:
    model = planning_model(working_mediator(), workshop_cep_missing=False)

    model.plan()

    assert model.state == "plan_ready"
    assert model.notice is None


def test_the_notice_is_not_shown_before_a_plan_is_ready() -> None:
    model = planning_model(working_mediator(), workshop_cep_missing=True)

    assert model.state == "idle"
    assert model.notice is None


def test_a_failed_plan_has_no_notice_even_without_the_cep() -> None:
    mediator = FakeMediator().reply(ReadShoppingList, Err(UnreadableShoppingList(("x",))))
    model = planning_model(mediator, workshop_cep_missing=True)

    model.plan()

    assert model.state == "error"
    assert model.notice is None


def test_the_notice_is_off_by_default() -> None:
    model = view_model(working_mediator())
    model.text = EIGHT_LINES
    model.plan()

    assert model.notice is None
