import unicodedata

import pytest

from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers, ShoppingListLine
from cava.core.planning.application.handlers.read_shopping_list_handler import ReadShoppingListHandler
from cava.core.planning.application.queries.read_shopping_list import ReadShoppingList, UnreadableShoppingList
from cava.core.planning.infrastructure.csv_shopping_list_reader import CsvShoppingListReader
from cava.core.shared_kernel.result import Err, Ok

HEADER = "qty;EAN;MPN;brand;model;alternatives;used_allowed\n"
ROWS = (
    "2;0730143314442;100-100001015BOX;AMD;Ryzen 5 7600;;\n"
    "1;4711081234562;;Galax;RTX 4070 Super 1-Click OC;"
    "4006381333931,,Asus,RTX 4070 Super Dual|,TUF-1,Asus,RTX 4070 Super TUF;sim\n"
)
EXAMPLE_LINES = (
    ShoppingListLine(
        "AMD Ryzen 5 7600",
        2,
        accepted_items=(ItemIdentifiers("0730143314442", "100-100001015BOX", "AMD", "Ryzen 5 7600"),),
    ),
    ShoppingListLine(
        "Galax RTX 4070 Super 1-Click OC",
        1,
        used_allowed=True,
        accepted_items=(
            ItemIdentifiers(ean="4711081234562", brand="Galax", model="RTX 4070 Super 1-Click OC"),
            ItemIdentifiers(ean="4006381333931", brand="Asus", model="RTX 4070 Super Dual"),
            ItemIdentifiers(mpn="TUF-1", brand="Asus", model="RTX 4070 Super TUF"),
        ),
    ),
)
NO_LINES = ("the list has no lines",)


def read(content: str | bytes) -> tuple[ShoppingListLine, ...]:
    result = ReadShoppingListHandler(CsvShoppingListReader()).handle(ReadShoppingList(content))
    assert isinstance(result, Ok), result
    return result.value.lines


def problems_of(content: str | bytes) -> tuple[str, ...]:
    result = ReadShoppingListHandler(CsvShoppingListReader()).handle(ReadShoppingList(content))
    assert isinstance(result, Err), result
    return result.error.problems


@pytest.mark.parametrize(
    "content",
    [
        HEADER + ROWS,
        ROWS,
        (HEADER + ROWS).replace(";", "\t"),
        ROWS.replace(";", "\t"),
        (HEADER + ROWS).replace("\n", "\r\n"),
        (HEADER + ROWS).encode(),
        (HEADER + ROWS).encode("utf-8-sig"),
        "\ufeff" + HEADER + ROWS,
        (HEADER + ROWS).encode("cp1252"),
        "\n ; ;\n" + HEADER.upper() + "\n" + ROWS + ";;;;;;\n",
        "qty; EAN ;MPN\n" + ROWS,
        (HEADER + ROWS).replace(";", " ; "),
    ],
    ids=[
        "example", "no header", "TAB", "TAB, no header", "CRLF", "UTF-8", "UTF-8 with BOM", "pasted BOM", "cp1252",
        "blank rows and an upper-case header", "a shorter header", "spaces",
    ],
)  # fmt: skip
def test_every_way_of_writing_the_example_gives_equal_lines(content: str | bytes) -> None:
    assert read(content) == EXAMPLE_LINES


def test_the_reader_sets_no_refs_no_products_and_keeps_the_default_cap() -> None:
    assert [(line.refs, line.accepted_products, line.extra_units_cap) for line in read(ROWS)] == [((), (), 1)] * 2


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252"])
def test_accents_survive_every_encoding(encoding: str) -> None:
    [line] = read("1;;;Aço;Memória 16 GB;;não".encode(encoding))

    assert line.accepted_items == (ItemIdentifiers(brand="Aço", model="Memória 16 GB"),)
    assert (line.label, line.used_allowed) == ("Aço Memória 16 GB", False)


@pytest.mark.parametrize(
    ("cells", "label"),
    [
        ("123;MPN;Brand;Model", "Brand Model"),
        ("123;MPN;Brand;", "Brand MPN"),
        ("123;MPN;;Model", "Model"),
        ("123;MPN;;", "MPN"),
        ("123;;;", "EAN 123"),
        ("123;;Brand;", "EAN 123"),
        (";;Brand;", "Brand"),
    ],
)
def test_the_label_uses_the_best_name_of_the_main_item(cells: str, label: str) -> None:
    [line] = read(f"1;{cells};4006381333931,X,Other,Thing")

    assert line.label == label


def test_the_first_row_that_is_not_blank_chooses_the_separator() -> None:
    [first, second] = read("\n1\t\t\tAMD\tRyzen; box\n1\t\t\tAMD\tCooler;x")
    [_, line] = read("1;123\n1;;;AMD;Ryzen\tbox")

    assert (first.accepted_items[0].model, second.accepted_items[0].model) == ("Ryzen; box", "Cooler;x")
    assert line.accepted_items[0].model == "Ryzen\tbox"


def test_quotes_keep_separators_and_quotes_inside_a_cell() -> None:
    [line] = read('1; ;;"LG; Brasil"; "Monitor 27"" UltraGear"')

    assert line.accepted_items == (ItemIdentifiers(brand="LG; Brasil", model='Monitor 27" UltraGear'),)


def test_commas_after_the_third_belong_to_the_model_and_trailing_fields_may_be_missing() -> None:
    [line] = read("1;123;;;;4006381333931|,M-1,Asus|, ,Asus, Dual, 12 GB, white ")

    assert line.accepted_items[1:] == (
        ItemIdentifiers(ean="4006381333931"),
        ItemIdentifiers(mpn="M-1", brand="Asus"),
        ItemIdentifiers(brand="Asus", model="Dual, 12 GB, white"),
    )


@pytest.mark.parametrize(
    ("text", "used_allowed"),
    [
        *((text, True) for text in ("sim", "s", "yes", "y", "true", "1", "SIM", "True")),
        *((text, False) for text in ("não", "nao", "n", "no", "false", "0", "", "  ", "NÃO", "False")),
        (unicodedata.normalize("NFD", "não"), False),
    ],
)
def test_used_allowed(text: str, used_allowed: bool) -> None:
    [line] = read(f"1;123;;;;;{text}")

    assert line.used_allowed is used_allowed


@pytest.mark.parametrize(("text", "quantity"), [("1", 1), ("999999999", 999_999_999), (" 007 ", 7)])
def test_a_whole_quantity_is_read(text: str, quantity: int) -> None:
    assert read(f"{text};123")[0].quantity == quantity


@pytest.mark.parametrize("ean", ["0730143314442", "0 730143-314442", "123"])
def test_an_ean_of_digits_spaces_and_hyphens_is_kept_as_given(ean: str) -> None:
    assert read(f"1;{ean}")[0].accepted_items == (ItemIdentifiers(ean=ean),)


# Refused lists


@pytest.mark.parametrize("quantity", ["0", "", "-1", "1.5", "1,0", "two", "1000000000", "+1", "1e3", "²", "\u0661"])
def test_a_quantity_that_is_not_a_whole_number_in_range_is_refused(quantity: str) -> None:
    [problem] = problems_of(f"{quantity};123")

    assert problem.startswith("row 1: ")
    assert "quantity" in problem


@pytest.mark.parametrize(
    ("row", "part"),
    [
        ("1;;;;", "main item"),
        ("1;;;;;4006381333931", "main item"),
        ("1;4,71108E+12", "4,71108E+12"),
        ("1;ABC", "ABC"),
        ("1;123;;;;4006381333931||123", "alternative 2"),
        ("1;123;;;;123|", "alternative 2"),
        ("1;123;;;;,,,", "alternative 1"),
        ("1;123;;;;12X", "12X"),
        ("1;123;;;;;talvez", "talvez"),
        ("1;123;;;;;;8", "7"),
        ("1;123;;;;;;", "7"),
        ('1;123;;;"Ryzen" 5', "quot"),
        ('1;123;;;"Ryzen', "quot"),
    ],
)
def test_each_problem_of_a_row_is_named_with_the_row(row: str, part: str) -> None:
    [problem] = problems_of(f"1;456\n\n{row}")

    assert problem.startswith("row 3: ")
    assert part in problem


@pytest.mark.parametrize(
    "header",
    ["qty;MPN;EAN", "qty;EAN;MPN;brand;model;used_allowed", "qty;;MPN", HEADER.strip() + ";refs", "qty,EAN,MPN"],
)
def test_a_wrong_header_is_refused(header: str) -> None:
    [problem, *_] = problems_of(f"{header}\n1;123")

    assert problem.startswith("row 1: ")


def test_a_header_after_the_first_row_is_not_a_header() -> None:
    [problem, *_] = problems_of("1;123\nqty;EAN")

    assert problem.startswith("row 2: ")


def test_every_problem_is_reported_at_once_with_its_row() -> None:
    problems = problems_of('qty;EAN\n0;123\n1;456\n1;4,71108E+12\n1;"a"b\n\nx;;;;;;talvez')

    assert [problem.split(":")[0] for problem in problems] == ["row 2", "row 4", "row 5", *["row 7"] * 3]
    assert UnreadableShoppingList(problems).message.count("row ") == 6


def test_a_row_is_numbered_by_its_first_line_when_a_cell_has_line_breaks() -> None:
    [problem] = problems_of('1;;;AMD;"Ryzen\n5"\n0;123')

    assert problem.startswith("row 3: ")


@pytest.mark.parametrize(
    "content", ["", b"", "\n \n\t\n", ";;;\n;;", HEADER, HEADER.strip() + ";", b"\xef\xbb\xbf", "qty"]
)
def test_a_list_without_lines_is_refused(content: str | bytes) -> None:
    assert problems_of(content) == NO_LINES


def test_bytes_that_neither_encoding_reads_are_refused() -> None:
    [problem] = problems_of(b"1;123;;Bra\x81nd")

    assert "UTF-8" in problem
    assert "Windows-1252" in problem
