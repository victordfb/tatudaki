from datetime import date
from decimal import Decimal

import pytest

from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.discounts.application.commands.add_cashback_rule import (
    AddCashbackRule,
    InvalidCashbackRule,
    ProviderKindConflict,
    RuleAdded,
    RuleChanged,
    RuleUnchanged,
    UnknownCashbackSource,
)
from cava.core.discounts.application.commands.set_cashback_enabled import (
    CashbackSwitched,
    SetCashbackEnabled,
    UnknownCashbackProvider,
)
from cava.core.discounts.application.queries.list_cashback_rules import ListCashbackRules
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok
from cava.desktop.cashback_model import CashbackForm, build_cashback_rows
from cava.desktop.cashback_view_model import CashbackViewModel
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.formatting import INVALID_AMOUNT, INVALID_DATE, INVALID_PERCENT
from cava.desktop.messages import (
    CASHBACK_FIELD_PROVIDER_MISSING,
    CASHBACK_FIELD_SOURCE_MISSING,
    COUPON_FIELD_VALUE_MISSING,
    UNEXPECTED_ERROR,
)
from tests.desktop_review_world import a_rule, a_source
from tests.desktop_world import FakeMediator

SOURCES = (a_source("kabum", "Kabum"), a_source("pichau", "Pichau"))


def a_form(**overrides: object) -> CashbackForm:
    fields: dict[str, object] = {"source": "Kabum", "provider": "Méliuz", "percent": "3,5"}
    fields.update(overrides)
    return CashbackForm(**fields)  # type: ignore[arg-type]


def build(*lists: tuple[object, ...]) -> tuple[CashbackViewModel, FakeMediator]:
    mediator = FakeMediator().reply(ListCashbackRules, *(lists or ((),))).reply(ListSourcesHealth, SOURCES)
    return CashbackViewModel(mediator, ImmediateDispatcher()), mediator


def test_a_rule_row_shows_source_provider_terms_kind_status_origin_and_version() -> None:
    row = build_cashback_rows((a_rule(),))[0]

    assert row.label == "Kabum / Méliuz"
    assert row.terms == "3,5% (teto R$ 40,00, mínimo R$ 100,00, até 31/01/2027)"
    assert row.kind == "Portal"
    assert row.status == "Ativo"
    assert row.origin == "Manual"
    assert row.version_text == "versão 1"
    assert row.provider_enabled is True
    assert row.void_text is None


def test_a_store_program_a_switched_off_provider_and_the_portal_origin() -> None:
    row = build_cashback_rows((a_rule(kind="source_program", enabled=False, origin="portal", void=True),))[0]

    assert row.kind == "Programa da loja"
    assert row.status == "Desligado"
    assert row.origin == "Portal"
    assert row.void_text == "perde com cupom de fora"
    assert row.provider_enabled is False


def test_a_rule_without_conditions_shows_only_the_rate() -> None:
    row = build_cashback_rows((a_rule(percent="5", cap=None, minimum=None, valid_until=None),))[0]

    assert row.terms == "5%"


def test_only_some_conditions_are_listed() -> None:
    row = build_cashback_rows((a_rule(cap="10.00", minimum=None, valid_until=date(2027, 2, 1)),))[0]

    assert row.terms == "3,5% (teto R$ 10,00, até 01/02/2027)"


def test_nothing_is_sent_at_construction() -> None:
    _, mediator = build(())

    assert mediator.sent == []


def test_refresh_reads_the_rules_and_the_source_names() -> None:
    view_model, mediator = build((a_rule(),))

    view_model.refresh()

    assert mediator.sent == [ListCashbackRules(), ListSourcesHealth()]
    assert view_model.sources == ("Kabum", "Pichau")
    assert len(view_model.rows) == 1
    assert view_model.state == "ready"


def test_the_form_becomes_an_add_cashback_rule_command() -> None:
    form = a_form(
        kind="source_program",
        cap="40,00",
        minimum="100,00",
        valid_until="31/01/2027",
        void_with_outside_coupons=True,
    )

    assert form.to_command() == Ok(
        AddCashbackRule(
            source="Kabum",
            provider="Méliuz",
            kind="source_program",
            percent=Decimal("3.5"),
            cap=Money.of("40.00"),
            minimum=Money.of("100.00"),
            valid_until=date(2027, 1, 31),
            void_with_outside_coupons=True,
        )
    )


def test_blank_optionals_become_none_and_the_text_is_trimmed() -> None:
    result = a_form(source=" Kabum ", provider=" Méliuz ", cap=" ", minimum="", valid_until="").to_command()

    assert result == Ok(AddCashbackRule("Kabum", "Méliuz", "portal", Decimal("3.5"), None, None, None, False))


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"source": ""}, CASHBACK_FIELD_SOURCE_MISSING),
        ({"provider": "  "}, CASHBACK_FIELD_PROVIDER_MISSING),
        ({"percent": ""}, COUPON_FIELD_VALUE_MISSING),
        ({"percent": "101"}, INVALID_PERCENT),
        ({"percent": "0"}, INVALID_PERCENT),
        ({"percent": "3,555"}, INVALID_PERCENT),
        ({"cap": "x"}, INVALID_AMOUNT),
        ({"minimum": "-3"}, INVALID_AMOUNT),
        ({"valid_until": "31-01-2027"}, INVALID_DATE),
    ],
)
def test_local_validation_refuses_with_a_pt_br_message(overrides: dict[str, object], message: str) -> None:
    assert a_form(**overrides).to_command() == Err(message)


def test_an_invalid_form_sends_nothing() -> None:
    view_model, mediator = build(())

    view_model.add(a_form(percent="x"))

    assert mediator.sent == []
    assert view_model.error == INVALID_PERCENT


@pytest.mark.parametrize(
    ("outcome", "message"),
    [
        (RuleAdded(1), "Regra adicionada (versão 1)."),
        (RuleChanged(2), "Regra alterada: nova versão 2."),
        (RuleUnchanged(2), "Nada mudou: os termos já eram estes."),
    ],
)
def test_the_outcome_of_adding_a_rule_is_said_in_pt_br(outcome: object, message: str) -> None:
    view_model, mediator = build((a_rule(),))
    mediator.reply(AddCashbackRule, outcome)

    view_model.add(a_form())

    assert view_model.message == message
    assert view_model.error is None
    assert mediator.sent_types()[-2:] == [ListCashbackRules, ListSourcesHealth]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (UnknownCashbackSource("Foo"), "A fonte Foo não é conhecida."),
        (InvalidCashbackRule("the english reason"), "Os dados da regra de cashback não são válidos."),
        (ProviderKindConflict("Méliuz", "portal"), "Méliuz já tem regras do tipo Portal; use o mesmo tipo."),
        (
            ProviderKindConflict("Loja", "source_program"),
            "Loja já tem regras do tipo Programa da loja; use o mesmo tipo.",
        ),
    ],
)
def test_add_errors_are_translated(error: object, expected: str) -> None:
    view_model, mediator = build(())
    mediator.reply(AddCashbackRule, Err(error))

    view_model.add(a_form())

    assert view_model.error == expected
    assert view_model.message is None


def test_switching_a_provider_off_sends_the_command_and_reads_the_rules() -> None:
    off = a_rule(enabled=False)
    view_model, mediator = build((a_rule(),), (off,))
    view_model.refresh()
    mediator.sent.clear()
    mediator.reply(SetCashbackEnabled, CashbackSwitched("Méliuz", False, True))

    view_model.set_enabled("Méliuz", False)

    assert mediator.sent[0] == SetCashbackEnabled("Méliuz", False)
    assert view_model.message == "Méliuz desligado."
    assert view_model.rows[0].status == "Desligado"


def test_switching_a_provider_on() -> None:
    view_model, mediator = build((a_rule(enabled=False),))
    mediator.reply(SetCashbackEnabled, CashbackSwitched("Méliuz", True, True))

    view_model.set_enabled("Méliuz", True)

    assert view_model.message == "Méliuz ligado."


def test_switching_to_the_state_it_already_has_says_so() -> None:
    view_model, mediator = build((a_rule(),))
    mediator.reply(SetCashbackEnabled, CashbackSwitched("Méliuz", True, False))

    view_model.set_enabled("Méliuz", True)

    assert view_model.message == "Já estava assim."


def test_an_unknown_provider_is_translated() -> None:
    view_model, mediator = build(())
    mediator.reply(SetCashbackEnabled, Err(UnknownCashbackProvider("Foo")))

    view_model.set_enabled("Foo", True)

    assert view_model.error == "Foo não tem regra de cashback."


def test_an_unexpected_exception_shows_the_unexpected_message() -> None:
    view_model, mediator = build(())
    mediator.reply(AddCashbackRule, RuntimeError("boom"))

    view_model.add(a_form())

    assert view_model.error == UNEXPECTED_ERROR
    assert view_model.state == "error"


def test_a_failed_read_keeps_the_previous_rows() -> None:
    view_model, mediator = build((a_rule(),))
    view_model.refresh()
    mediator.reply(ListCashbackRules, RuntimeError("boom"))

    view_model.refresh()

    assert view_model.error == UNEXPECTED_ERROR
    assert len(view_model.rows) == 1
