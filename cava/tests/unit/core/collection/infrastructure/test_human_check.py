"""Every sign of a human check, and what must never be taken for one."""

import unicodedata
from datetime import datetime
from pathlib import Path

import pytest

from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.human_check import asks_for_human_check
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

URL = "https://shop.example/produto/1"
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
FIXTURES = Path(__file__).parents[4] / "fixtures"
SAVED_PAGES = sorted(FIXTURES.glob("*/*.html"))
CHECK_PAGE = FIXTURES / "mercado_livre" / "verification.html"
AMAZON_CHECK_PAGE = FIXTURES / "amazon_br" / "captcha.html"
MAGALU_CHECK_PAGE = FIXTURES / "magazine_luiza" / "captcha.html"
PHRASES = [
    "você não é um robô",
    "você é humano",
    "verify you are human",
    "verifying you are human",
    "are you a robot",
]


def asks(html: str = "<title>Loja</title><h1>Produto</h1>", *, url: str = URL, final_url: str | None = None) -> bool:
    return asks_for_human_check(LoadedPage(url, final_url or url, 200, html, NOW))


@pytest.mark.parametrize("segment", ["account-verification", "captcha", "challenge", "Captcha"])
@pytest.mark.parametrize("address", ["https://shop.example/{}", "https://other.example/gz/{}/v2?go=x", "/{}/"])
def test_a_redirect_to_a_check_address(segment: str, address: str) -> None:
    assert asks(final_url=address.format(segment))


@pytest.mark.parametrize(
    "final_url",
    [
        "https://shop.example/captcha-reader",
        "https://shop.example/produto/challenge-coin",
        "https://shop.example/produto/1?next=/captcha",
        "https://shop.example/produto/1#/challenge",
        "https://captcha.example/produto/1",
    ],
)
def test_only_a_whole_segment_of_the_path_is_a_sign(final_url: str) -> None:
    assert not asks(final_url=final_url)


def test_an_address_is_a_sign_only_when_a_redirect_led_there() -> None:
    page = "https://shop.example/captcha"

    assert not asks(url=page)
    assert not asks(url=page, final_url="https://www.shop.example/captcha")


@pytest.mark.parametrize("phrase", PHRASES)
@pytest.mark.parametrize("tag", ["title", "h1", "h2"])
def test_a_phrase_in_the_title_or_a_heading(phrase: str, tag: str) -> None:
    assert asks(f"<{tag}>Loja: {phrase}?</{tag}>")
    assert asks(f"<{tag}>{phrase.upper()}</{tag}>")
    assert asks(f"<{tag}>{unicodedata.normalize('NFD', phrase)}</{tag}>")
    assert asks(f"<{tag}>{phrase.replace(' ', '&nbsp;\n ')}</{tag}>")


def test_a_phrase_split_by_inline_tags_or_in_a_later_heading() -> None:
    assert asks("<h1>Confirme que <b>você é</b> <i>humano</i></h1>")
    assert asks("<h1>Loja</h1><h2>Ajuda</h2><h2>Are you a robot?</h2>")


@pytest.mark.parametrize("phrase", PHRASES)
@pytest.mark.parametrize("tag", ["p", "h3", "button", "script", "noscript", "template"])
def test_a_phrase_elsewhere_is_not_a_sign(phrase: str, tag: str) -> None:
    assert not asks(f"<title>Loja</title><h1>Produto</h1><{tag}>{phrase}</{tag}>")


@pytest.mark.parametrize("title", ["just a moment", "um momento", "attention required! | cloudflare"])
def test_a_whole_title(title: str) -> None:
    for text in (title, title.title(), f"{title}...", f"{title}…", f" {title}. \n"):
        assert asks(f"<title>{text}</title>"), text
    assert not asks(f"<title>{title} de lazer</title>")
    assert not asks(f"<title>Jogo {title}</title>")
    assert not asks(f"<title>Loja</title><h1>{title}</h1>")


@pytest.mark.parametrize("element_id", ["challenge-form", "challenge-running", "px-captcha"])
def test_an_element_id(element_id: str) -> None:
    assert asks(f'<div><form id="{element_id}"></form></div>')
    assert not asks(f'<div id="{element_id}-2" class="{element_id}">{element_id}</div>')
    assert not asks(f'<template><div id="{element_id}"></div></template>')


def test_the_saved_check_page_is_recognized_by_its_content_alone() -> None:
    assert asks(CHECK_PAGE.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "path",
    [page for page in SAVED_PAGES if page not in (CHECK_PAGE, AMAZON_CHECK_PAGE, MAGALU_CHECK_PAGE)],
    ids=lambda page: f"{page.parent.name}-{page.stem}",
)
def test_no_other_saved_page_is_a_check(path: Path) -> None:
    assert not asks(path.read_text(encoding="utf-8"))


def test_the_saved_amazon_check_page_is_recognized_by_its_content_and_its_redirect() -> None:
    html = AMAZON_CHECK_PAGE.read_text(encoding="utf-8")

    assert asks(html, final_url="https://www.amazon.com.br/errors/validateCaptcha")
    assert asks(html.replace("<h4>", "<h1>").replace("</h4>", "</h1>"))
    assert asks('<input type="text" id="captchacharacters">')


def test_the_saved_magazine_luiza_check_page_is_recognized_by_its_content_alone() -> None:
    html = MAGALU_CHECK_PAGE.read_text(encoding="utf-8")

    assert asks(html)
    assert asks(html, final_url="https://www.magazineluiza.com.br/p/ghe0ba2bj1/")


@pytest.mark.parametrize("tag", ["title", "h1", "h2"])
def test_amazons_robot_check_phrase_in_the_title_or_a_heading(tag: str) -> None:
    assert asks(f"<{tag}>Digite os caracteres que você vê abaixo</{tag}>")


def test_amazons_robot_check_phrase_in_a_paragraph_is_not_a_sign() -> None:
    assert not asks("<h1>Produto</h1><p>Digite os caracteres que você vê abaixo</p>")


def test_a_redirect_to_the_amazon_validation_address_is_a_sign_but_the_same_product_address_is_not() -> None:
    assert asks(final_url="https://www.amazon.com.br/errors/validateCaptcha")
    assert not asks(url="https://www.amazon.com.br/validatecaptcha")
    assert not asks(final_url="https://www.amazon.com.br/dp/B0CXAMD760?x=validatecaptcha")


def test_the_saved_pages_cover_the_four_sources() -> None:
    names = {(page.parent.name, page.stem) for page in SAVED_PAGES}

    portals = {"meliuz"}
    assert {source for source, _ in names} - portals == {
        "kabum",
        "pichau",
        "terabyte",
        "mercado_livre",
        "amazon_br",
        "magazine_luiza",
    }
    assert portals <= {source for source, _ in names}
    assert {source for source, name in names if name == "product_not_found"} == {
        "kabum",
        "pichau",
        "terabyte",
        "amazon_br",
        "magazine_luiza",
    }


@pytest.mark.parametrize(
    "html",
    [
        '<script src="https://www.google.com/recaptcha/api.js"></script><h1>Ryzen 5 7600</h1>',
        '<div class="g-recaptcha" id="newsletter-captcha"></div><h1>Ryzen 5 7600</h1>',
        "<title>Robô aspirador com captcha</title><h1>Robô aspirador</h1>",
        "<h1>Kit robô educacional</h1><p>Você não é um robô? Resolva o captcha.</p>",
        "<h2>Leitor de captcha para robô</h2>",
        "",
    ],
)
def test_a_normal_page_that_mentions_or_loads_a_captcha_is_not_a_check(html: str) -> None:
    assert not asks(html)
