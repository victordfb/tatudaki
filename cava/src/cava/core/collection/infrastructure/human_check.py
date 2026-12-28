"""The signs that a site asks for a person. They are assumptions: nobody has compared them with real pages.

A wrong match stops a whole source, while a missed check is still an unreadable page, so the signs are narrow.
A captcha script is not one of them, because normal pages load it for login and newsletter forms.
"""

import unicodedata
from urllib.parse import urlsplit

from cava.core.collection.infrastructure.browser.page_reader import LoadedPage
from cava.core.collection.infrastructure.connectors.html_document import HtmlDocument

_ADDRESS_SEGMENTS = frozenset({"account-verification", "captcha", "challenge", "validatecaptcha"})
_PHRASES = (
    "você não é um robô",
    "você é humano",
    "verify you are human",
    "verifying you are human",
    "are you a robot",
    "digite os caracteres que você vê",
)
_WHOLE_TITLES = frozenset({"just a moment", "um momento", "attention required! | cloudflare"})
_ELEMENT_IDS = frozenset({"challenge-form", "challenge-running", "px-captcha", "captchacharacters"})


def asks_for_human_check(page: LoadedPage) -> bool:
    if _led_to_a_check(page):
        return True
    document = HtmlDocument.parse(page.html)
    title = _normalized(document.title or "")
    if title.rstrip(".… ") in _WHOLE_TITLES:
        return True
    texts = (title, *(_normalized(heading) for heading in document.headings()))
    return any(phrase in text for text in texts for phrase in _PHRASES) or not _ELEMENT_IDS.isdisjoint(
        document.element_ids()
    )


def _led_to_a_check(page: LoadedPage) -> bool:
    """Only segments a redirect added: a product may have one of these words as its own address."""
    added_segments = _path_segments(page.final_url) - _path_segments(page.requested_url)
    return not _ADDRESS_SEGMENTS.isdisjoint(added_segments)


def _path_segments(url: str) -> frozenset[str]:
    return frozenset(urlsplit(url).path.lower().split("/"))


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())
