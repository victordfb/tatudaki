import csv
import io
import re
import unicodedata
from collections.abc import Iterator, Sequence
from dataclasses import dataclass

from cava.core.planning.application.commands.create_buy_plan import ItemIdentifiers, ShoppingListLine
from cava.core.planning.application.queries.read_shopping_list import ShoppingListRead, UnreadableShoppingList
from cava.core.shared_kernel.result import Err, Ok, Result

_COLUMNS = ("qty", "EAN", "MPN", "brand", "model", "alternatives", "used_allowed")
_BYTE_ORDER_MARK = "\ufeff"
_QUANTITY = re.compile(r"0*[1-9][0-9]{0,8}")
_EAN_CELL = re.compile(r"[0-9\s\-\u2010\u2011]*")  # the separators that identification removes from a GTIN
_USED_ALLOWED = frozendict(
    dict.fromkeys(("sim", "s", "yes", "y", "true", "1"), True)
    | dict.fromkeys(("", "não", "nao", "n", "no", "false", "0"), False)
)


@dataclass(frozen=True, slots=True)
class _Row:
    number: int  # of its first line in the text, blank ones included
    cells: tuple[str, ...]  # trimmed


@dataclass(frozen=True, slots=True)
class _BrokenRow:
    number: int
    reason: str


class CsvShoppingListReader:
    """Reads the text and CSV list format of docs/product.md, "Cava shopping-list lines"."""

    def read(self, content: str | bytes) -> Result[ShoppingListRead, UnreadableShoppingList]:
        text = _text_of(content)
        if text is None:
            return Err(UnreadableShoppingList(("the file is neither UTF-8 nor Windows-1252 text",)))
        lines: list[ShoppingListLine] = []
        problems: list[str] = []
        for index, row in enumerate(_rows_of(text)):
            if isinstance(row, _BrokenRow):
                problems.append(f"row {row.number}: broken quoting ({row.reason})")
                continue
            if index == 0 and row.cells[0].casefold() == _COLUMNS[0]:
                row_problems = _header_problems(row.cells)
            else:
                line, row_problems = _line_from(row.cells)
                lines.append(line)
            problems.extend(f"row {row.number}: {problem}" for problem in row_problems)
        if not lines and not problems:
            problems.append("the list has no lines")
        return Err(UnreadableShoppingList(tuple(problems))) if problems else Ok(ShoppingListRead(tuple(lines)))


def _text_of(content: str | bytes) -> str | None:
    if isinstance(content, str):
        return content.removeprefix(_BYTE_ORDER_MARK)
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return None


def _rows_of(text: str) -> Iterator[_Row | _BrokenRow]:
    """The rows that are not blank."""
    reader = csv.reader(
        io.StringIO(text, newline=""),  # keeps the line breaks inside quotes
        delimiter=_separator_of(text),
        skipinitialspace=True,  # so that quotes after "; " still count
        strict=True,
    )
    while True:
        number = reader.line_num + 1
        try:
            cells = tuple(cell.strip() for cell in next(reader))
        except StopIteration:
            return
        except csv.Error as error:
            yield _BrokenRow(number, str(error))  # the next row starts at the next line
            continue
        if any(cells):
            yield _Row(number, cells)


def _separator_of(text: str) -> str:
    first_row = next((line for line in io.StringIO(text, newline="") if line.strip()), "")
    return "\t" if "\t" in first_row else ";"


def _header_problems(cells: Sequence[str]) -> list[str]:
    names = [cell.casefold() for cell in cells]
    while not names[-1]:
        names.pop()
    if names == [column.casefold() for column in _COLUMNS[: len(names)]]:
        return []
    return ["the header must name the columns " + ", ".join(_COLUMNS) + ", in this order"]


def _line_from(cells: Sequence[str]) -> tuple[ShoppingListLine, list[str]]:
    """The line and its problems; with any problem, the line is not to be used."""
    problems: list[str] = []
    if len(cells) > len(_COLUMNS):
        problems.append(f"it has {len(cells)} cells, and at most {len(_COLUMNS)} are allowed")
    padded = (*cells, *[""] * len(_COLUMNS))[: len(_COLUMNS)]
    quantity_text, ean, mpn, brand, model, alternatives_text, used_text = padded

    quantity = int(quantity_text) if _QUANTITY.fullmatch(quantity_text) else 0
    if quantity == 0:
        problems.append(f'the quantity must be a whole number from 1 to 999999999, got "{quantity_text}"')
    main_item = _item_from((ean, mpn, brand, model))
    if main_item == ItemIdentifiers():
        problems.append("the main item has no EAN, MPN, brand or model")
    problems.extend(_ean_problems("", main_item))
    alternatives = _alternatives_from(alternatives_text)
    for number, alternative in enumerate(alternatives, start=1):
        if alternative == ItemIdentifiers():
            problems.append(f"alternative {number} is empty")
        problems.extend(_ean_problems(f"alternative {number}: ", alternative))
    used_allowed = _USED_ALLOWED.get(unicodedata.normalize("NFC", used_text).casefold())
    if used_allowed is None:
        problems.append(f'used_allowed must be "sim" or "não", got "{used_text}"')
    line = ShoppingListLine(
        label=_label_of(main_item),
        quantity=quantity,
        used_allowed=bool(used_allowed),
        accepted_items=(main_item, *alternatives),
    )
    return line, problems


def _alternatives_from(text: str) -> tuple[ItemIdentifiers, ...]:
    if not text:
        return ()
    # At most three splits: commas after the third belong to the model.
    return tuple(_item_from(alternative.split(",", 3)) for alternative in text.split("|"))


def _item_from(fields: Sequence[str]) -> ItemIdentifiers:
    ean, mpn, brand, model = (field.strip() or None for field in (*fields, "", "", "")[:4])
    return ItemIdentifiers(ean=ean, mpn=mpn, brand=brand, model=model)


def _ean_problems(where: str, item: ItemIdentifiers) -> list[str]:
    if item.ean is None or _EAN_CELL.fullmatch(item.ean):
        return []
    return [f'{where}the EAN may have only digits, spaces and hyphens, got "{item.ean}"']


def _label_of(item: ItemIdentifiers) -> str:
    match item:
        case ItemIdentifiers(brand=str(brand), model=str(model)):
            return f"{brand} {model}"
        case ItemIdentifiers(brand=str(brand), mpn=str(mpn)):
            return f"{brand} {mpn}"
        case ItemIdentifiers(model=str(model)):
            return model
        case ItemIdentifiers(mpn=str(mpn)):
            return mpn
        case ItemIdentifiers(ean=str(ean)):
            return f"EAN {ean}"
        case _:
            return item.brand or ""
