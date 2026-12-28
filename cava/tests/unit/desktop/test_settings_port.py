import pytest

from cava.desktop.messages import BAD_RUN_TIME, CEP_INVALID, DUPLICATE_RUN_TIME, NO_RUN_TIMES
from cava.desktop.settings_port import FieldProblem, SettingsForm, form_problems, normalize_cep


def a_form(cep: str = "01310100", times: tuple[str, ...] = ("09:00",)) -> SettingsForm:
    return SettingsForm(cep, times, True, None)


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("01310-100", "01310100"),
        ("01310 100", "01310100"),
        ("  01310100  ", "01310100"),
        ("01310\t100", "01310100"),
        ("", ""),
        ("abc", "abc"),
        ("01.310-100", "01.310100"),
    ],
)
def test_the_cep_loses_only_dashes_and_spaces(typed: str, expected: str) -> None:
    assert normalize_cep(typed) == expected


def test_a_good_form_has_no_problem() -> None:
    assert form_problems(a_form()) == ()


def test_an_empty_cep_is_not_a_problem() -> None:
    assert form_problems(a_form(cep="")) == ()


@pytest.mark.parametrize("cep", ["abc", "1234", "123456789", "0131010a", "01310.100"])
def test_a_bad_cep_is_a_pt_br_problem_on_the_cep_field(cep: str) -> None:
    assert form_problems(a_form(cep=cep)) == (FieldProblem("workshop_cep", CEP_INVALID),)


def test_a_cep_with_a_dash_is_fine() -> None:
    assert form_problems(a_form(cep="01310-100")) == ()


@pytest.mark.parametrize("entry", ["8:00", "25:00", "24:00", "09:60", "9:5", "ab:cd", "", "09:00 ", "09-00"])
def test_a_bad_time_is_refused(entry: str) -> None:
    assert form_problems(a_form(times=(entry,))) == (FieldProblem("run_times", BAD_RUN_TIME),)


@pytest.mark.parametrize("entry", ["00:00", "23:59", "09:05"])
def test_the_edges_of_the_day_are_fine(entry: str) -> None:
    assert form_problems(a_form(times=(entry,))) == ()


def test_no_times_is_refused() -> None:
    assert form_problems(a_form(times=())) == (FieldProblem("run_times", NO_RUN_TIMES),)


def test_a_repeated_time_is_refused_naming_it() -> None:
    assert form_problems(a_form(times=("09:00", "10:00", "09:00"))) == (
        FieldProblem("run_times", DUPLICATE_RUN_TIME.format(time="09:00")),
    )


def test_problems_of_both_fields_come_together() -> None:
    problems = form_problems(a_form(cep="x", times=()))

    assert [problem.field for problem in problems] == ["workshop_cep", "run_times"]


def test_the_pt_br_messages_are_the_ones_of_the_plan() -> None:
    assert CEP_INVALID == "O CEP deve ter 8 dígitos."
    assert NO_RUN_TIMES == "Informe ao menos um horário (HH:MM)."
    assert BAD_RUN_TIME == "Horário inválido: use HH:MM, de 00:00 a 23:59."


def test_a_general_problem_is_a_valid_field() -> None:
    assert FieldProblem("general", "x").field == "general"
