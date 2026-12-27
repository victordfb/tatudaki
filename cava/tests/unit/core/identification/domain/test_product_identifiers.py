import pytest

from cava.core.identification.domain.product_identifiers import (
    BrandedMpn,
    BrandModel,
    CodeText,
    Gtin,
    ProductIdentifiers,
)

EAN = "0730143314442"
MPN = "100-100001015BOX"


# GTIN


@pytest.mark.parametrize("text", ["0730143314442", "730143314442", "00730143314442"])
def test_every_way_of_writing_a_gtin_gives_the_same_one(text: str) -> None:
    assert Gtin.parse(text) == Gtin("00730143314442")


def test_a_gtin_with_a_wrong_check_digit_is_refused() -> None:
    assert Gtin.parse("0730143314443") is None


@pytest.mark.parametrize(
    ("text", "gtin_14"),
    [
        ("96385074", "00000096385074"),
        ("730143314442", "00730143314442"),
        ("4006381333931", "04006381333931"),
        ("10730143314449", "10730143314449"),
    ],
)
def test_the_four_lengths_are_accepted_and_padding_changes_nothing(text: str, gtin_14: str) -> None:
    parsed = Gtin.parse(text)

    assert parsed is not None
    assert parsed.value == gtin_14
    assert Gtin.parse(gtin_14) == parsed


@pytest.mark.parametrize("position", range(14))
def test_the_check_digit_notices_any_single_wrong_digit(position: int) -> None:
    code = "10730143314449"
    wrong = [code[:position] + digit + code[position + 1 :] for digit in "0123456789" if digit != code[position]]

    assert [Gtin.parse(text) for text in wrong] == [None] * 9


@pytest.mark.parametrize(
    "text", ["0730-1433 14442", " 0730143314442\n", "0730\u00a0143\t314442", "0730\u2010143314442"]
)
def test_spaces_and_hyphens_in_a_gtin_do_not_count(text: str) -> None:
    assert Gtin.parse(text) == Gtin.parse(EAN)


@pytest.mark.parametrize(
    "text",
    [
        "",
        " - ",
        "ABCDEFGHIJKLM",
        "073014331444X",
        "EAN 0730143314442",
        "0730.143314442",
        "+730143314442",
        "\u0660\u0667\u0663\u0660\u0661\u0664\u0663\u0663\u0661\u0664\u0664\u0664\u0662",  # Arabic-Indic digits
        "\uff10730143314442",  # a full-width zero
        "073014331444\u00b2",
        "7",
        "1234565",  # 7 digits
        "963850740",  # 9 digits
        "0096385074",  # 10 digits: a valid GTIN-8 with zeros, but not a GTIN length
        "00096385074",  # 11 digits
        "000730143314442",  # 15 digits
        "00000000",
        "000000000000",
        "0000000000000",
        "00000000000000",
    ],
)
def test_what_is_not_a_gtin_is_refused(text: str) -> None:
    assert Gtin.parse(text) is None


@pytest.mark.parametrize("value", [EAN, "00730143314443", "00000000000000", "0073014331444X"])
def test_a_gtin_cannot_be_built_from_an_invalid_value(value: str) -> None:
    with pytest.raises(ValueError, match="GTIN"):
        Gtin(value)


# Brand, MPN and model


def test_letter_case_and_separators_do_not_count() -> None:
    one, other = BrandedMpn.parse("AMD", MPN), BrandedMpn.parse("amd", "100100001015box")

    assert one is not None
    assert one == other
    assert hash(one) == hash(other)


@pytest.mark.parametrize(
    "separator",
    [
        " ",
        "\t",
        "\n",
        "\u00a0",
        "-",
        "\u2010",
        "\u2011",
        "\u2012",
        "\u2013",
        "\u2014",
        "\u2015",
        "\u2212",
        "\ufe58",
        "\ufe63",
        "\uff0d",
        "_",
        ".",
        "/",
    ],
)
def test_every_separator_is_removed_from_brand_mpn_and_model(separator: str) -> None:
    brand, code = f"A{separator}MD{separator}", f"{separator}100{separator}{separator}10"

    assert BrandedMpn.parse(brand, code) == BrandedMpn.parse("AMD", "10010")
    assert BrandModel.parse(brand, code) == BrandModel.parse("AMD", "10010")


@pytest.mark.parametrize("character", ["+", "#", "(", ",", ":", "&", "*", "\\", "|", "é", "0"])
def test_every_other_character_counts(character: str) -> None:
    assert BrandedMpn.parse("WD", f"SN850X{character}") != BrandedMpn.parse("WD", "SN850X")
    assert BrandedMpn.parse(f"WD{character}", "SN850X") != BrandedMpn.parse("WD", "SN850X")


def test_the_same_mpn_under_two_brands_is_two_identifiers() -> None:
    assert BrandedMpn.parse("AMD", MPN) != BrandedMpn.parse("Intel", MPN)


def test_a_brand_has_no_aliases() -> None:
    assert BrandedMpn.parse("WD", "SN850X") != BrandedMpn.parse("Western Digital", "SN850X")


def test_brand_and_mpn_are_not_mixed_up() -> None:
    assert BrandedMpn.parse("AB", "C1") != BrandedMpn.parse("A", "BC1")


@pytest.mark.parametrize("unusable", [None, "", "  ", "-", " _./\u2014- "])
def test_an_mpn_or_model_needs_a_brand_and_a_code(unusable: str | None) -> None:
    assert BrandedMpn.parse(unusable, MPN) is None
    assert BrandedMpn.parse("AMD", unusable) is None
    assert BrandModel.parse(unusable, "Ryzen 5 7600") is None
    assert BrandModel.parse("AMD", unusable) is None


def test_the_text_is_kept_as_given() -> None:
    mpn = BrandedMpn.parse("amd", MPN)

    assert mpn is not None
    assert (mpn.brand.text, mpn.mpn.text) == ("amd", MPN)


def test_a_code_text_cannot_be_built_with_nothing_to_compare() -> None:
    with pytest.raises(ValueError, match="nothing to compare"):
        CodeText("-")


# All of them together


def test_the_identifiers_take_every_usable_text() -> None:
    identifiers = ProductIdentifiers.from_texts((EAN, "4006381333931"), "AMD", "Ryzen 5 7600", MPN)

    assert identifiers.gtins == {Gtin("00730143314442"), Gtin("04006381333931")}
    assert identifiers.mpn == BrandedMpn.parse("AMD", MPN)
    assert identifiers.model == BrandModel.parse("AMD", "Ryzen 5 7600")


def test_an_unusable_code_is_ignored_and_the_others_count() -> None:
    assert ProductIdentifiers.from_texts(("0730143314443", EAN), "AMD", mpn=MPN) == ProductIdentifiers.from_texts(
        (EAN,), "AMD", mpn=MPN
    )
    assert ProductIdentifiers.from_texts(("0730143314443",), "AMD", mpn=MPN).mpn == BrandedMpn.parse("AMD", MPN)
    without_brand = ProductIdentifiers.from_texts((EAN,), None, "Ryzen", MPN)
    assert without_brand == ProductIdentifiers.from_texts((EAN,))
    assert ProductIdentifiers.from_texts((), "AMD", "Ryzen", " - ").model == BrandModel.parse("AMD", "Ryzen")


def test_two_ways_of_writing_one_gtin_are_one() -> None:
    assert len(ProductIdentifiers.from_texts((EAN, "730143314442")).gtins) == 1


def test_no_usable_text_gives_no_identifier() -> None:
    assert ProductIdentifiers.from_texts() == ProductIdentifiers()
    assert ProductIdentifiers.from_texts(("",), "-", "", None) == ProductIdentifiers()


def test_mpn_and_model_share_one_brand() -> None:
    mpn, model = BrandedMpn.parse("AMD", MPN), BrandModel.parse("Intel", "Core")

    with pytest.raises(ValueError, match="same brand"):
        ProductIdentifiers(mpn=mpn, model=model)
    assert ProductIdentifiers(mpn=mpn, model=BrandModel.parse("amd", "Ryzen")).mpn == mpn
