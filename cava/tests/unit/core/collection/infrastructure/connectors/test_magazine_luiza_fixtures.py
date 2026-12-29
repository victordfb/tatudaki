"""Guards the hand-built pages against codes that no real Magalu page has (the Amazon ASIN lesson, Q59)."""

import re
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[5] / "fixtures" / "magazine_luiza"
PAGES = sorted(FOLDER.glob("*.html"))
REAL_SHAPE = re.compile(r"(?:[a-z0-9]{10}|[0-9]{9}|[0-9]{7})")
PRODUCT_PATH = re.compile(r"""href=["'][^"']*?/p/(?P<code>[^/"'?#]+)""", re.IGNORECASE)
OWN_CODE_TEXT = re.compile(r"Código (?P<code>[0-9A-Za-z]+)")
PRODUCT_PAGES = [page for page in PAGES if page.name.startswith("product_") and page.name != "product_not_found.html"]


def test_the_fixture_folder_is_not_empty() -> None:
    assert len(PAGES) == 23


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.stem)
def test_every_code_in_a_saved_page_has_a_real_shape(page: Path) -> None:
    html = page.read_text(encoding="utf-8")
    codes = [match["code"] for match in PRODUCT_PATH.finditer(html)] + [
        match["code"] for match in OWN_CODE_TEXT.finditer(html)
    ]

    for code in codes:
        assert REAL_SHAPE.fullmatch(code), f"{code!r} in {page.name} has no real Magalu shape"


@pytest.mark.parametrize("page", PRODUCT_PAGES, ids=lambda page: page.stem)
def test_the_product_fixtures_carry_the_codes_the_tests_use(page: Path) -> None:
    html = page.read_text(encoding="utf-8")

    assert "kc5de7e3gb" in html
    assert "0217201" in html
    assert "Código 238980500" in html


def test_the_search_fixture_uses_the_three_real_shapes() -> None:
    html = (FOLDER / "search_results.html").read_text(encoding="utf-8")
    codes = {match["code"] for match in PRODUCT_PATH.finditer(html)}

    assert {"ghe0ba2bj1", "238980500", "0217201"} <= codes
    assert {len(code) for code in codes} == {7, 9, 10}


@pytest.mark.parametrize("page", PAGES, ids=lambda page: page.stem)
def test_every_saved_page_says_that_it_is_hand_built(page: Path) -> None:
    html = page.read_text(encoding="utf-8")

    assert "Hand-built" in html
    assert "not a copy of a real" in html
