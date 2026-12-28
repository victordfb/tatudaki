import copy
import json
from pathlib import Path
from typing import Any

import pytest

from cava.app.shipping_settings import ShippingSettings, ShippingSettingsRejected, load_shipping_settings
from cava.core.collection.domain.shipping import Cep
from cava.core.planning.domain.offer import FeeCharge
from cava.core.planning.domain.source_shipping import SourceShippingEstimate, SourceShippingRate
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

EXAMPLE_FILE = Path(__file__).parents[3] / "shipping-settings.example.json"

VALID: dict[str, Any] = {
    "workshop_cep": "01310100",
    "rules": [
        {"source": "Pichau", "fee_per_order": "29.90", "free_from": "500.00"},
        {"source": "Kabum", "fee_per_item": "10.00"},
    ],
    "estimates": [
        {"source": "Terabyte", "fee": "45.00", "handling_business_days": 0, "shipping_business_days": 6},
    ],
}


def loaded(tmp_path: Path, document: Any) -> ShippingSettings | ShippingSettingsRejected:
    path = tmp_path / "settings.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    result = load_shipping_settings(path)
    return result.value if isinstance(result, Ok) else result.error


def rejection(tmp_path: Path, document: Any) -> str:
    outcome = loaded(tmp_path, document)
    assert isinstance(outcome, ShippingSettingsRejected), outcome
    return outcome.message


def edited(*path: str | int, value: Any = None, remove: bool = False) -> dict[str, Any]:
    document = copy.deepcopy(VALID)
    target: Any = document
    for step in path[:-1]:
        target = target[step]
    if remove:
        del target[path[-1]]
    else:
        target[path[-1]] = value
    return document


def test_a_valid_file_gives_the_cep_the_rules_and_the_estimates(tmp_path: Path) -> None:
    assert loaded(tmp_path, VALID) == ShippingSettings(
        Cep("01310100"),
        (
            SourceShippingRate("Pichau", Money.of("29.90"), Money.of("500.00"), FeeCharge.PER_ORDER),
            SourceShippingRate("Kabum", Money.of("10.00"), None, FeeCharge.PER_ITEM),
        ),
        (SourceShippingEstimate("Terabyte", Money.of("45.00"), 0, 6),),
    )


def test_either_list_may_be_empty(tmp_path: Path) -> None:
    settings = loaded(tmp_path, {"workshop_cep": "01310100", "rules": [], "estimates": []})

    assert settings == ShippingSettings(Cep("01310100"), (), ())


def test_the_example_file_loads() -> None:
    result = load_shipping_settings(EXAMPLE_FILE)

    assert isinstance(result, Ok)
    assert [(rate.source, rate.charge) for rate in result.value.rates] == [
        ("Pichau", FeeCharge.PER_ORDER),
        ("Kabum", FeeCharge.PER_ITEM),
    ]
    assert [estimate.source for estimate in result.value.estimates] == ["Terabyte"]


def test_a_missing_file_is_rejected_with_its_path(tmp_path: Path) -> None:
    result = load_shipping_settings(tmp_path / "absent.json")

    assert isinstance(result, Err)
    assert str(tmp_path / "absent.json") in result.error.message


def test_invalid_json_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")

    result = load_shipping_settings(path)

    assert isinstance(result, Err)
    assert "invalid JSON" in result.error.message
    assert str(path) in result.error.message


def test_a_file_with_a_utf_8_bom_loads(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(VALID).encode("utf-8"))

    result = load_shipping_settings(path)

    assert isinstance(result, Ok)
    assert result.value.workshop_cep == Cep("01310100")


def test_a_file_that_is_not_utf_8_is_an_error_result_and_never_an_exception(tmp_path: Path) -> None:
    path = tmp_path / "settings.json"
    path.write_bytes(b'{"workshop_cep": "\xff\xfe\x00"}')

    result = load_shipping_settings(path)

    assert isinstance(result, Err)
    assert "not valid UTF-8" in result.error.message
    assert str(path) in result.error.message


@pytest.mark.parametrize(
    ("document", "fragments"),
    [
        ([], ("the document", "object")),
        (edited("surprise", value=1), ("unknown key 'surprise'", "the document")),
        (edited("workshop_cep", remove=True), ("missing key 'workshop_cep'",)),
        (edited("rules", remove=True), ("missing key 'rules'",)),
        (edited("estimates", remove=True), ("missing key 'estimates'",)),
        (edited("rules", 0, "colour", value="x"), ("unknown key 'colour'", "rules[0]")),
        (edited("rules", 1, "source", remove=True), ("missing key 'source'", "rules[1]")),
        (edited("estimates", 0, "fee", remove=True), ("missing key 'fee'", "estimates[0]")),
        (edited("estimates", 0, "handling_business_days", remove=True), ("handling_business_days", "estimates[0]")),
        (edited("rules", value={}), ("'rules'", "list")),
        (edited("workshop_cep", value="1234567"), ("workshop_cep", "8 digits")),
        (edited("workshop_cep", value="123456789"), ("workshop_cep", "8 digits")),
        (edited("workshop_cep", value="0131010a"), ("workshop_cep", "8 digits")),
        (edited("workshop_cep", value=1310100), ("workshop_cep", "8 digits")),
        (edited("rules", 0, "fee_per_order", value=29.9), ("fee_per_order", "rules[0]", "decimal string")),
        (edited("rules", 0, "fee_per_order", value="abc"), ("fee_per_order", "rules[0]", "decimal string")),
        (edited("rules", 0, "free_from", value=500), ("free_from", "rules[0]", "decimal string")),
        (edited("estimates", 0, "fee", value=45), ("'fee'", "estimates[0]", "decimal string")),
        (edited("estimates", 0, "shipping_business_days", value=-1), ("shipping_business_days", "negative")),
        (edited("estimates", 0, "handling_business_days", value=-2), ("handling_business_days", "negative")),
        (edited("estimates", 0, "shipping_business_days", value=2.5), ("shipping_business_days", "integer")),
        (edited("estimates", 0, "shipping_business_days", value="6"), ("shipping_business_days", "integer")),
        (edited("estimates", 0, "shipping_business_days", value=True), ("shipping_business_days", "integer")),
        (edited("estimates", 0, "handling_business_days", value=False), ("handling_business_days", "integer")),
        (edited("rules", 0, "fee_per_item", value="1.00"), ("rules[0]", "exactly one")),
        (
            edited("rules", 0, "fee_per_order", remove=True),
            ("rules[0]", "exactly one"),
        ),
        (edited("rules", 1, "free_from", value="0.00"), ("rules[1]",)),
        (edited("rules", 0, "fee_per_order", value="-1.00"), ("rules[0]",)),
        (edited("rules", 0, "source", value=" "), ("source", "blank")),
        (edited("rules", 1, "source", value="Pichau"), ("duplicate source 'Pichau'", "rules[1]")),
        (
            edited("estimates", value=[VALID["estimates"][0], VALID["estimates"][0]]),
            ("duplicate source 'Terabyte'", "estimates[1]"),
        ),
    ],
    ids=lambda value: "" if not isinstance(value, tuple) else value[0][:30],
)
def test_a_wrong_file_is_rejected_naming_the_place_and_the_problem(
    tmp_path: Path, document: Any, fragments: tuple[str, ...]
) -> None:
    message = rejection(tmp_path, document)

    for fragment in fragments:
        assert fragment in message, message


def test_a_rule_with_a_free_threshold_of_zero_is_refused_when_created(tmp_path: Path) -> None:
    assert "rules[0]" in rejection(tmp_path, edited("rules", 0, "free_from", value="0.00"))


def test_an_empty_workshop_cep_means_not_filled_in_and_is_accepted(tmp_path: Path) -> None:
    outcome = loaded(tmp_path, {"workshop_cep": "", "rules": [], "estimates": []})

    assert isinstance(outcome, ShippingSettings)
    assert outcome.workshop_cep is None
    assert outcome.rates == ()
    assert outcome.estimates == ()


def test_an_empty_workshop_cep_keeps_the_rules_and_estimates(tmp_path: Path) -> None:
    outcome = loaded(tmp_path, edited("workshop_cep", value=""))

    assert isinstance(outcome, ShippingSettings)
    assert outcome.workshop_cep is None
    assert len(outcome.rates) == 2
    assert len(outcome.estimates) == 1


def test_the_workshop_cep_key_is_still_required_even_when_it_may_be_empty(tmp_path: Path) -> None:
    message = rejection(tmp_path, {"rules": [], "estimates": []})

    assert "missing key 'workshop_cep'" in message


@pytest.mark.parametrize("value", ["1234", "123456789", "0131010a", " ", "01310-100", 12345678, None, [], 0])
def test_a_filled_in_workshop_cep_must_still_be_exactly_eight_digits(tmp_path: Path, value: Any) -> None:
    message = rejection(tmp_path, edited("workshop_cep", value=value))

    assert "workshop_cep" in message
    assert "8 digits" in message


def test_a_filled_in_cep_is_a_cep(tmp_path: Path) -> None:
    outcome = loaded(tmp_path, edited("workshop_cep", value="01310100"))

    assert isinstance(outcome, ShippingSettings)
    assert outcome.workshop_cep == Cep("01310100")


def test_the_example_file_keeps_its_fake_cep_and_the_readme_states_the_empty_rule() -> None:
    example = json.loads(EXAMPLE_FILE.read_text(encoding="utf-8"))
    readme = (EXAMPLE_FILE.parent / "README.md").read_text(encoding="utf-8")

    assert example["workshop_cep"] == "00000000"
    assert '`""` (empty string' in readme
