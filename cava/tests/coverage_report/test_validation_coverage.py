"""Prints how much of the validation list the local data covers; run it with `-m coverage_report -s`.

It only reads the database named by CAVA_COVERAGE_DATABASE and checks the shape of the report, never a number.
"""

import os
import re

import pytest

from cava.app.composition_root import build_collected_offer_catalog, build_mediator, build_source_connectors
from cava.core.collection.infrastructure.browser.browser_settings import BrowserSettings
from cava.core.planning.application.queries.coverage_report import CoverageReport
from cava.core.planning.infrastructure.in_memory import InMemoryCashbackCatalog, InMemoryCouponCatalog
from cava.core.shared_kernel.clock import SaoPauloClock
from cava.core.shared_kernel.result import Err, Ok
from tests.coverage_report_support import CoverageNotConfiguredError, format_report, open_read_only, settings_from

pytestmark = pytest.mark.coverage_report

SUMMARY = re.compile(r"\d+/50 found on 4 sources")


def test_the_validation_list_against_the_local_data(tmp_path_factory: pytest.TempPathFactory) -> None:
    try:
        settings = settings_from(os.environ)
    except CoverageNotConfiguredError as not_configured:
        asked_for_without_data = str(not_configured)
    else:
        asked_for_without_data = ""
    if asked_for_without_data:
        pytest.fail(asked_for_without_data, pytrace=False)
    clock = SaoPauloClock()
    connectors = build_source_connectors(BrowserSettings(tmp_path_factory.mktemp("profiles")), clock)
    engine = open_read_only(settings.database)
    try:
        mediator = build_mediator(
            engine=engine,
            clock=clock,
            offer_catalog=build_collected_offer_catalog(engine, connectors.sources(), ()),
            coupon_catalog=InMemoryCouponCatalog(),
            cashback_catalog=InMemoryCashbackCatalog(),
            source_connectors=connectors,
        )

        result = mediator.send(CoverageReport(settings.shopping_list.read_bytes()))
    finally:
        engine.dispose()

    match result:
        case Err(error):
            pytest.fail(f"the validation list could not be read: {error}")
        case Ok(view):
            report = format_report(view)
    print()
    print(report)
    if settings.output is not None:
        settings.output.write_text(report, encoding="utf-8", newline="\n")
    assert view.total == 50
    assert SUMMARY.fullmatch(view.summary)
