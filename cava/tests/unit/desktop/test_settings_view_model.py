from dataclasses import replace
from pathlib import Path
from typing import Any

from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import BAD_RUN_TIME, CEP_INVALID, NO_RUN_TIMES, SETTINGS_SAVED, SETTINGS_UNREADABLE
from cava.desktop.settings_port import (
    FieldProblem,
    NotSaved,
    Saved,
    SaveOutcome,
    SettingsForm,
    SettingsOverview,
)
from cava.desktop.settings_view_model import SettingsViewModel


def an_overview(cep: str = "01310100", times: tuple[str, ...] = ("09:00", "21:30")) -> SettingsOverview:
    form = SettingsForm(cep, times, True, False, 2, 1)
    return SettingsOverview(
        form, Path("data"), Path("data") / "shipping-settings.json", (("kafka", "Kafka: desativado"),)
    )


class FakeGateway:
    def __init__(self, overview: SettingsOverview | None = None, outcome: SaveOutcome | None = None) -> None:
        self.overview = overview or an_overview()
        self.outcome: SaveOutcome = outcome or Saved()
        self.saved: list[SettingsForm] = []
        self.loads = 0
        self.fail_with: Exception | None = None

    def load(self) -> SettingsOverview:
        self.loads += 1
        if self.fail_with is not None:
            raise self.fail_with
        return self.overview

    def validate(self, form: SettingsForm) -> tuple[FieldProblem, ...]:
        return ()

    def save(self, form: SettingsForm) -> SaveOutcome:
        self.saved.append(form)
        if self.fail_with is not None:
            raise self.fail_with
        return self.outcome


def form_of(model: SettingsViewModel) -> SettingsForm:
    assert model.form is not None
    return model.form


def loaded(gateway: FakeGateway | None = None) -> tuple[SettingsViewModel, FakeGateway]:
    gateway = gateway or FakeGateway()
    model = SettingsViewModel(gateway, ImmediateDispatcher())
    model.load()
    return model, gateway


def test_loading_fills_the_overview_and_the_form() -> None:
    model, gateway = loaded()

    assert model.state == "ready"
    assert model.form == gateway.overview.form
    assert model.data_directory == Path("data")
    assert model.shipping_file == Path("data") / "shipping-settings.json"
    assert gateway.loads == 1


def test_before_loading_there_is_nothing_to_show() -> None:
    model = SettingsViewModel(FakeGateway(), ImmediateDispatcher())

    assert model.state == "loading"
    assert model.overview is None
    assert model.data_directory is None
    assert model.shipping_file is None
    assert model.cep_prompt_visible is False


def test_the_prompt_shows_with_an_empty_cep_and_hides_with_one() -> None:
    empty, _ = loaded(FakeGateway(an_overview(cep="")))
    filled, _ = loaded(FakeGateway(an_overview(cep="01310100")))

    assert empty.cep_prompt_visible is True
    assert filled.cep_prompt_visible is False


def test_a_load_that_raises_is_an_error_with_a_pt_br_message() -> None:
    gateway = FakeGateway()
    gateway.fail_with = OSError("disk gone")

    model, _ = loaded(gateway)

    assert model.state == "error"
    assert model.message == SETTINGS_UNREADABLE.format(reason="disk gone")
    assert model.overview is None


def test_a_good_save_reaches_the_gateway_normalized_and_confirms() -> None:
    model, gateway = loaded()
    typed = replace(form_of(model), workshop_cep="30130-010")

    model.save(typed)

    assert gateway.saved == [replace(typed, workshop_cep="30130010")]
    assert model.state == "saved"
    assert model.message == SETTINGS_SAVED
    assert model.problems == {}
    assert model.cep_prompt_visible is False


def test_after_a_save_the_prompt_follows_the_saved_cep() -> None:
    model, _ = loaded(FakeGateway(an_overview(cep="")))
    assert model.cep_prompt_visible is True

    model.save(replace(form_of(model), workshop_cep="01310-100"))

    assert model.cep_prompt_visible is False


def test_a_cep_with_letters_never_reaches_the_gateway() -> None:
    model, gateway = loaded()

    model.save(replace(form_of(model), workshop_cep="abc"))

    assert gateway.saved == []
    assert model.state == "error"
    assert model.problems == {"workshop_cep": CEP_INVALID}
    assert model.message == CEP_INVALID == "O CEP deve ter 8 dígitos."


def test_no_times_and_a_bad_time_have_their_own_messages() -> None:
    model, gateway = loaded()

    model.save(replace(form_of(model), run_times=()))
    assert model.message == NO_RUN_TIMES == "Informe ao menos um horário (HH:MM)."
    model.save(replace(form_of(model), run_times=("8:00",)))
    assert model.message == BAD_RUN_TIME == "Horário inválido: use HH:MM, de 00:00 a 23:59."

    assert gateway.saved == []
    assert model.problems == {"run_times": BAD_RUN_TIME}


def test_the_gateway_refusing_a_save_shows_its_problems() -> None:
    gateway = FakeGateway(outcome=NotSaved((FieldProblem("general", "Não foi possível salvar as configurações: x"),)))
    model, _ = loaded(gateway)

    model.save(form_of(model))

    assert model.state == "error"
    assert model.problems == {"general": "Não foi possível salvar as configurações: x"}
    assert model.message == "Não foi possível salvar as configurações: x"


def test_a_gateway_that_raises_on_save_is_a_not_saved_message() -> None:
    model, gateway = loaded()
    gateway.fail_with = RuntimeError("boom")

    model.save(form_of(model))

    assert model.state == "error"
    assert "boom" in (model.message or "")
    assert "general" in model.problems


def test_a_fixed_form_saves_after_an_error_and_clears_the_problems() -> None:
    model, gateway = loaded()
    model.save(replace(form_of(model), workshop_cep="abc"))

    model.save(replace(form_of(model), workshop_cep="01310100"))

    assert model.problems == {}
    assert model.state == "saved"
    assert len(gateway.saved) == 1


def test_listeners_hear_every_change() -> None:
    gateway = FakeGateway()
    model = SettingsViewModel(gateway, ImmediateDispatcher())
    heard: list[str] = []
    model.add_listener(lambda: heard.append(model.state))

    model.load()
    model.save(replace(gateway.overview.form, workshop_cep="abc"))

    assert heard == ["loading", "ready", "error"]


def test_a_save_while_saving_is_ignored() -> None:
    class Held:
        def __init__(self) -> None:
            self.pending: list[Any] = []

        def run_in_background(self, work: Any, on_done: Any) -> None:
            self.pending.append((work, on_done))

    held = Held()
    gateway = FakeGateway()
    model = SettingsViewModel(gateway, held)
    model.load()
    work, done = held.pending.pop()
    done(work())

    model.save(form_of(model))
    model.save(form_of(model))

    assert model.state == "saving"
    assert len(held.pending) == 1


def test_the_browser_view_model_is_kept_for_the_screen() -> None:
    model = SettingsViewModel(FakeGateway(), ImmediateDispatcher())

    assert model.browser is None
