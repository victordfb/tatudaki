from datetime import date, datetime
from typing import get_args
from uuid import uuid4

import pytest

from cava.core.planning.application.commands.create_buy_plan import (
    CreateBuyPlanError,
    InvalidShoppingList,
    MissingShippingFees,
    PlanningFailed,
)
from cava.core.planning.application.commands.replan_remaining import (
    NothingRecorded,
    NothingRemaining,
    NotToBuy,
    ReplanListNotFound,
    ReplanRemainingError,
)
from cava.core.planning.application.queries.get_plan import PlanNotFound as PlanNotFoundOnRead
from cava.core.planning.application.queries.read_shopping_list import UnreadableShoppingList
from cava.core.purchasing.application.commands.dismiss_purchase_list import DismissPurchaseListError
from cava.core.purchasing.application.commands.errors import InvalidPurchaseRequest, ListDismissed, ListNotFound
from cava.core.purchasing.application.commands.mark_list_to_buy import (
    ListHasNoPlan,
    MarkListToBuyError,
    QuoteListCannotBeBought,
)
from cava.core.purchasing.application.commands.record_purchase import (
    ListNotMarkedToBuy,
    OrderAlreadyRecorded,
    OrderNotFound,
    PlacedInTheFuture,
    PlanSuperseded,
    RecordPurchaseError,
)
from cava.core.purchasing.application.commands.record_purchase import PlanNotFound as PlanNotFoundOnRecord
from cava.core.purchasing.application.queries.get_purchase_status import PurchaseListNotMarked
from cava.core.shared_kernel.messaging import NoHandlerRegistered
from cava.desktop.messages import (
    GENERIC_ERROR,
    UNEXPECTED_ERROR,
    describe_error,
    describe_warning,
    payment_name,
    shipping_basis_name,
    translated_error_types,
    unfulfillable_reason,
)
from tests.desktop_world import a_warning, an_unfulfillable

_ALIASES = [CreateBuyPlanError, ReplanRemainingError, MarkListToBuyError, RecordPurchaseError, DismissPurchaseListError]


@pytest.mark.parametrize("alias", _ALIASES, ids=lambda alias: alias.__name__)
def test_every_error_of_the_commands_the_screens_send_is_translated(alias: object) -> None:
    members = get_args(alias.__value__)  # type: ignore[attr-defined]
    assert members
    missing = [member.__name__ for member in members if member not in translated_error_types()]
    assert missing == []


@pytest.mark.parametrize(
    "error_type", [UnreadableShoppingList, PlanNotFoundOnRead, PurchaseListNotMarked, NoHandlerRegistered]
)
def test_the_query_errors_the_screens_meet_are_translated(error_type: type) -> None:
    assert error_type in translated_error_types()


def test_invalid_list_shows_every_problem() -> None:
    text = describe_error(InvalidShoppingList(("linha 1: x", "linha 2: y")))
    assert text == "A lista é inválida: linha 1: x; linha 2: y"


def test_missing_fees_names_the_groups_and_the_file() -> None:
    text = describe_error(MissingShippingFees(("Kabum", "Pichau")))
    assert text == "Faltam fretes para: Kabum, Pichau. Preencha o arquivo shipping-settings.json."


def test_planning_failed_shows_the_reason() -> None:
    assert describe_error(PlanningFailed("sem tempo")) == "Não foi possível planejar: sem tempo"


def test_unreadable_list_shows_every_problem_with_its_row() -> None:
    text = describe_error(UnreadableShoppingList(("linha 2: quantidade inválida", "linha 5: vazio")))
    assert "linha 2: quantidade inválida" in text
    assert "linha 5: vazio" in text


def _record_errors() -> list[object]:
    list_id = uuid4()
    return [
        PlanNotFoundOnRecord(uuid4()),
        PlanSuperseded(uuid4(), uuid4()),
        OrderNotFound(uuid4(), 3),
        OrderAlreadyRecorded(uuid4()),
        ListNotMarkedToBuy(list_id),
        ListDismissed(list_id),
        PlacedInTheFuture(datetime(2030, 1, 1)),
        InvalidPurchaseRequest("x"),
    ]


def test_record_purchase_errors_each_give_a_distinct_pt_br_message() -> None:
    texts = [describe_error(error) for error in _record_errors() if not isinstance(error, PlanNotFoundOnRecord)]
    assert len(set(texts)) == len(texts)
    assert all(text != GENERIC_ERROR for text in texts)


def test_a_superseded_plan_is_said_to_have_refreshed_the_screen() -> None:
    assert "plano mais novo" in describe_error(PlanSuperseded(uuid4(), uuid4()))


def test_messages_never_leak_the_english_text_of_the_error() -> None:
    errors = [*_record_errors(), NotToBuy(uuid4(), False), NothingRecorded(uuid4()), NothingRemaining(uuid4())]
    errors += [ReplanListNotFound(uuid4()), ListNotFound(uuid4()), ListHasNoPlan(uuid4())]
    errors += [QuoteListCannotBeBought(uuid4())]
    for error in errors:
        english = error.message  # type: ignore[attr-defined]
        assert describe_error(error) != english


def test_missing_handler_is_an_unexpected_error() -> None:
    assert describe_error(NoHandlerRegistered(int)) == UNEXPECTED_ERROR


def test_unknown_error_falls_back_to_a_generic_message() -> None:
    assert describe_error(object()) == GENERIC_ERROR
    assert GENERIC_ERROR == "Não foi possível concluir a operação."


@pytest.mark.parametrize(
    "code",
    [
        "identifier_conflict",
        "no_usable_identifier",
        "ambiguous_model",
        "only_stale_offers",
        "only_undated_offers",
        "no_offers",
        "no_valid_combination",
    ],
)
def test_each_unfulfillable_code_has_a_pt_br_reason(code: str) -> None:
    reason = unfulfillable_reason(an_unfulfillable(code))
    assert "desconhecido" not in reason
    assert reason != code


def test_insufficient_stock_says_how_many_units_there_are() -> None:
    assert unfulfillable_reason(an_unfulfillable("insufficient_stock", 1)) == "estoque insuficiente (há 1 unidade)"
    assert unfulfillable_reason(an_unfulfillable("insufficient_stock", 3)) == "estoque insuficiente (há 3 unidades)"


def test_unknown_unfulfillable_code_is_named() -> None:
    assert unfulfillable_reason(an_unfulfillable("strange")) == "motivo desconhecido (strange)"


def test_payment_and_basis_names() -> None:
    assert payment_name("pix") == "PIX"
    assert payment_name("card") == "Cartão"
    assert shipping_basis_name("quote") == "cotado"
    assert shipping_basis_name("rule") == "regra"
    assert shipping_basis_name("estimate") == "estimado"
    assert shipping_basis_name(None) is None


def test_cpf_limit_warning_text() -> None:
    warning = a_warning()
    assert warning.latest_purchase_on == date(2026, 12, 20)
    assert describe_warning(warning) == "Atenção: limite por CPF já usado em 20/12/2026 (2 de 2 unidades)"
