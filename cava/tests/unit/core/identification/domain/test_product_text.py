import pytest

from cava.core.identification.domain.product_text import ProductText, TitleMark, marks_of

VARIANTS = [
    "Ti",
    "Super",
    "XT",
    "XTX",
    "X",
    "S",
    "SE",
    "Pro",
    "Max",
    "Plus",
    "Ultra",
    "Mini",
    "Lite",
    "Kit",
    "Kits",
    "Combo",
    "Bundle",
]
BUNDLE, KIT = TitleMark.BUNDLE, TitleMark.KIT


def words(*texts: str | None) -> set[str]:
    return set(ProductText.of(*texts).words)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Placa de Vídeo Memória Ação", {"PLACA", "VIDEO", "MEMORIA", "ACAO"}),
        ("Memo\u0301ria", {"MEMORIA"}),  # the accent as a character of its own
        ("Ryzen™ 5", {"RYZEN", "5"}),
        ("SSD/NVMe (M2)-Gen4_x", {"SSD", "NVME", "M2", "GEN4", "X"}),
        ("DDR5-6000", {"DDR5", "6000"}),
        ("M.2 v.x", {"M", "2", "V", "X"}),  # a point stays only between digits
        ("3.8GHz", {"3.8GHZ"}),
        ("3,8GHz", {"3.8GHZ"}),
        ("preto,azul", {"PRETO", "AZUL"}),
        ("SN850X+ novo", {"SN850X+", "NOVO"}),
        ("SN850X+", {"SN850X+"}),
        ("A+B", {"B"}),  # neither "+" ends a word, and "a" is dropped
        ("X + Y", {"X", "Y"}),
        ("", set()),
        ("--- + /", set()),
    ],
)
def test_a_text_is_split_into_comparable_words(text: str, expected: set[str]) -> None:
    assert words(text) == expected


def test_the_order_repetition_and_case_of_words_do_not_matter() -> None:
    assert ProductText.of("WD Black SN770") == ProductText.of("sn770 BLACK wd", "WD", None)


@pytest.mark.parametrize("unit", ["TB", "GB", "MB", "GHz", "MHz", "W", "mm"])
def test_a_number_and_its_unit_are_one_word(unit: str) -> None:
    joined = f"12{unit}".upper()

    assert words(f"12 {unit}") == words(f"12\u00a0 {unit.lower()}") == words(f"12{unit}") == {joined}
    assert words(f"1,5 {unit}") == {f"1.5{unit}".upper()}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12 meses", {"12", "MESES"}),
        ("4 GBps", {"4", "GBPS"}),  # another word that only starts like a unit
        ("SN770 W", {"SN770", "W"}),  # the digits belong to a model, not to a quantity
        ("2x8 GB", {"2X8GB"}),
        ("RTX 4070 12 GB", {"RTX", "4070", "12GB"}),
    ],
)
def test_only_a_quantity_joins_its_unit(text: str, expected: set[str]) -> None:
    assert words(text) == expected


def test_1000gb_is_not_1tb_and_rtx4070_is_not_two_words() -> None:
    assert words("1000GB").isdisjoint(words("1TB"))
    assert words("RTX4070") == {"RTX4070"}


@pytest.mark.parametrize("word", ["a", "o", "as", "os", "e", "de", "da", "do", "das", "dos", "com", "para", "em"])
def test_linking_words_are_dropped(word: str) -> None:
    assert words(f"cabo {word} {word.upper()} fonte") == {"CABO", "FONTE"}


def test_number_words_are_those_with_a_digit() -> None:
    assert ProductText.of("WD Black SN850X+ 1 TB Gen4 80+").number_words == {"SN850X+", "1TB", "GEN4", "80+"}


@pytest.mark.parametrize("variant", VARIANTS)
def test_every_variant_word_is_noticed(variant: str) -> None:
    assert ProductText.of(f"Placa {variant.lower()} Preta").variant_words == {variant.upper()}


def test_other_words_are_no_variant() -> None:
    assert ProductText.of("Placa Preta Titan Supermicro Profissional").variant_words == frozenset()


@pytest.mark.parametrize(
    ("title", "marks"),
    [
        ("Ryzen 5 7600 + Placa Mãe B650", {BUNDLE}),
        ("Combo Ryzen", {BUNDLE}),
        ("Super BUNDLE gamer", {BUNDLE}),
        ("Kit Memória 2x8GB", {KIT}),
        ("2 kits de fans", {KIT}),
        ("Kit Ryzen + B650", {BUNDLE, KIT}),
        ("Fonte 80 + Gold", set()),
        ("Fonte 80  + Gold", set()),
        ("Fonte 80 + Gold + Cabo", {BUNDLE}),
        ("Placa 1080 + Cabo", {BUNDLE}),
        ("Fonte 80+ Gold", set()),
        ("WD SN850X+", set()),
        ("WD SN850X+ 1TB", set()),
        ("Ryzen+B650", set()),
        ("Kitchen Combination", set()),
        ("Fonte +", set()),
        ("", set()),
    ],
)
def test_the_marks_of_a_title(title: str, marks: set[TitleMark]) -> None:
    assert marks_of(title) == marks
