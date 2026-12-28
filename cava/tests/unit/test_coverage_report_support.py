from datetime import datetime
from pathlib import Path
from uuid import uuid7

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from cava.app.database import create_database_engine, upgrade_database
from cava.core.planning.application.queries.coverage_report import (
    CoverageLineView,
    CoverageProductView,
    CoverageReportView,
    SourceCoverageView,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE
from tests.coverage_report_support import (
    DATABASE_VARIABLE,
    DEFAULT_LIST,
    LIST_VARIABLE,
    OUTPUT_VARIABLE,
    CoverageNotConfiguredError,
    format_report,
    open_read_only,
    settings_from,
)


def test_without_a_database_variable_the_message_says_what_to_set() -> None:
    with pytest.raises(CoverageNotConfiguredError, match=DATABASE_VARIABLE):
        settings_from({})


def test_a_blank_database_variable_is_missing() -> None:
    with pytest.raises(CoverageNotConfiguredError, match=DATABASE_VARIABLE):
        settings_from({DATABASE_VARIABLE: "  "})


def test_a_database_file_that_does_not_exist_is_refused_and_not_created(tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"

    with pytest.raises(CoverageNotConfiguredError, match="not an existing file"):
        settings_from({DATABASE_VARIABLE: str(missing)})

    assert not missing.exists()


def test_the_committed_list_is_the_default_and_there_is_no_output_file(tmp_path: Path) -> None:
    database = tmp_path / "cava.db"
    database.write_bytes(b"")

    settings = settings_from({DATABASE_VARIABLE: str(database)})

    assert (settings.database, settings.shopping_list, settings.output) == (database, DEFAULT_LIST, None)
    assert DEFAULT_LIST.name == "validation-list.csv"
    assert DEFAULT_LIST.is_file()


def test_another_list_and_an_output_file_can_be_given(tmp_path: Path) -> None:
    database, other_list = tmp_path / "cava.db", tmp_path / "other.csv"
    database.write_bytes(b"")
    other_list.write_text("x", encoding="utf-8")
    output = tmp_path / "report.txt"

    settings = settings_from(
        {DATABASE_VARIABLE: str(database), LIST_VARIABLE: str(other_list), OUTPUT_VARIABLE: str(output)}
    )

    assert (settings.shopping_list, settings.output) == (other_list, output)
    assert not output.exists()


def test_a_list_file_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    database = tmp_path / "cava.db"
    database.write_bytes(b"")

    with pytest.raises(CoverageNotConfiguredError, match="shopping list"):
        settings_from({DATABASE_VARIABLE: str(database), LIST_VARIABLE: str(tmp_path / "nope.csv")})


def test_the_read_only_engine_reads_and_refuses_every_write_and_does_not_migrate(tmp_path: Path) -> None:
    file = tmp_path / "cava.db"
    writable = create_database_engine(file)
    upgrade_database(writable)
    writable.dispose()
    engine = open_read_only(file)

    with engine.connect() as connection:
        assert connection.execute(text("select count(*) from products")).scalar_one() == 0
        with pytest.raises(OperationalError):
            connection.execute(text("delete from products"))
    engine.dispose()


def test_the_read_only_engine_does_not_create_a_missing_file(tmp_path: Path) -> None:
    file = tmp_path / "missing.db"
    engine = open_read_only(file)

    with pytest.raises(OperationalError), engine.connect():
        pass

    engine.dispose()
    assert not file.exists()


def test_the_report_is_printed_as_lines_then_the_summary() -> None:
    product = CoverageProductView(uuid7(), "Ryzen")
    view = CoverageReportView(
        (
            CoverageLineView(1, "AMD Ryzen", (product,), ("Kabum", "Pichau"), 2),
            CoverageLineView(2, "Intel Core", (), (), 0, "no_products"),
        ),
        (SourceCoverageView("Kabum", 1), SourceCoverageView("Pichau", 1)),
        2,
        datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE),
    )

    assert format_report(view).splitlines() == [
        "line | label | products | sources | review",
        "1 | AMD Ryzen | Ryzen | Kabum, Pichau | 2",
        "2 | Intel Core | no_products | - | 0",
        "",
        "Kabum: 1/2",
        "Pichau: 1/2",
        "awaiting review: 2",
        "1/2 found on 2 sources",
    ]
