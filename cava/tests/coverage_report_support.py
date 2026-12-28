from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, create_engine

from cava.core.planning.application.queries.coverage_report import CoverageReportView

DATABASE_VARIABLE = "CAVA_COVERAGE_DATABASE"
LIST_VARIABLE = "CAVA_VALIDATION_LIST"
OUTPUT_VARIABLE = "CAVA_COVERAGE_REPORT_FILE"
DEFAULT_LIST = Path(__file__).resolve().parents[1] / "validation" / "validation-list.csv"


class CoverageNotConfiguredError(Exception):
    pass


@dataclass(frozen=True)
class CoverageSettings:
    database: Path
    shopping_list: Path
    output: Path | None


def settings_from(environ: Mapping[str, str]) -> CoverageSettings:
    database_text = environ.get(DATABASE_VARIABLE, "").strip()
    if not database_text:
        raise CoverageNotConfiguredError(
            f"set {DATABASE_VARIABLE} to the Cava database file that holds the collected data"
        )
    database = Path(database_text)
    if not database.is_file():
        raise CoverageNotConfiguredError(f"{DATABASE_VARIABLE} names {database}, which is not an existing file")
    list_text = environ.get(LIST_VARIABLE, "").strip()
    shopping_list = Path(list_text) if list_text else DEFAULT_LIST
    if not shopping_list.is_file():
        raise CoverageNotConfiguredError(f"the shopping list {shopping_list} is not an existing file")
    output_text = environ.get(OUTPUT_VARIABLE, "").strip()
    return CoverageSettings(database, shopping_list, Path(output_text) if output_text else None)


def open_read_only(database: Path) -> Engine:
    """The file is only read: SQLite refuses every write, and the database is never created or migrated."""
    return create_engine(f"sqlite:///file:{database.resolve().as_posix()}?mode=ro&uri=true")


def format_report(view: CoverageReportView) -> str:
    lines = ["line | label | products | sources | review"]
    for line in view.lines:
        products = line.problem or ", ".join(product.name for product in line.products)
        sources = ", ".join(line.sources) or "-"
        lines.append(f"{line.line_number} | {line.label} | {products} | {sources} | {line.awaiting_review}")
    lines.append("")
    lines.extend(f"{each.source}: {each.lines_found}/{view.total}" for each in view.by_source)
    lines.append(f"awaiting review: {view.review_backlog}")
    lines.append(view.summary)
    return "\n".join(lines) + "\n"
