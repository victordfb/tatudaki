"""Variants of the saved Mercado Livre pages, with the offers that a test needs."""

import json
from typing import Any

from tests.conftest import changed, mercado_livre_page

SITE = "https://www.mercadolivre.com.br"
PRODUCT_URL = f"{SITE}/processador-amd-ryzen-5-7600/p/MLB21621"
SELLERS_URL = f"{SITE}/p/MLB21621/s"
ITEM_URL = "https://produto.mercadolivre.com.br/MLB-4300000001-processador-amd-ryzen-5-5600-am4-_JM"
PRODUCT = mercado_livre_page("product_ryzen_5_7600")
SELLERS_TWO = mercado_livre_page("sellers_two")
ITEM_USED = mercado_livre_page("item_used")

_STATE_START = '<script id="__PRELOADED_STATE__" type="application/json">'
_STRUCTURED_START = '<script type="application/ld+json">'

type Json = dict[str, Any]


def offer(
    number: int,
    amount: float | None = 1000,
    *,
    seller: int | None = None,
    pix: float | None = None,
    condition: str | None = "new",
    quantity: int | None = 5,
    **more: object,
) -> Json:
    """The offer `MLB<number>` of a seller with the same number, unless the test gives another."""
    seller_id = seller or number
    price = {"amount": amount, "currency_id": "BRL", "pix_amount": pix}
    fields = {"condition": condition, "available_quantity": quantity}
    return {
        "item_id": f"MLB{number}",
        "seller": {"id": seller_id, "nickname": f"Loja {seller_id}", "reputation": {"level_id": "5_green"}},
        "price": {name: value for name, value in price.items() if value is not None},
        **{name: value for name, value in fields.items() if value is not None},
        **more,
    }


def sellers_page(*offers: object, total: object = None, text: str = "") -> str:
    """A sellers page with these offers; `total` is their number unless given."""
    paging = {"total": len(offers) if total is None else total}
    page = with_state(SELLERS_TWO, {"initialState": {"sellers": {"results": list(offers), "paging": paging}}})
    return showing(page, text)


def item_page(data: object, text: str = "") -> str:
    return showing(with_state(ITEM_USED, {"initialState": {"offer": data}}), text)


def showing(html: str, text: str) -> str:
    """The page with one more paragraph in its content."""
    return changed(html, "</main>", f"<p>{text}</p></main>")


def state_of(html: str) -> Json:
    return _script_of(html, _STATE_START)


def with_state(html: str, state: object) -> str:
    return _with_script(html, _STATE_START, state)


def structured_of(html: str) -> Json:
    return _script_of(html, _STRUCTURED_START)


def with_structured(html: str, structured: object) -> str:
    return _with_script(html, _STRUCTURED_START, structured)


def _script_of(html: str, start: str) -> Json:
    begin, end = _content_of(html, start)
    content: Json = json.loads(html[begin:end])
    return content


def _with_script(html: str, start: str, content: object) -> str:
    begin, end = _content_of(html, start)
    return html[:begin] + json.dumps(content) + html[end:]


def _content_of(html: str, start: str) -> tuple[int, int]:
    begin = html.index(start) + len(start)
    return begin, html.index("</script>", begin)
