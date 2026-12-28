import pytest

from cava.core.collection.infrastructure.connectors.shipping_quote_text import (
    business_days_of,
    fee_of,
    says_not_delivered,
)
from cava.core.shared_kernel.money import Money


@pytest.mark.parametrize(
    ("text", "fee"),
    [
        ("R$ 39,90", "39.90"),
        ("R$39,90", "39.90"),
        ("  R$   39,90  ", "39.90"),
        ("R$ 1.299,90", "1299.90"),
        ("R$ 5,00", "5.00"),
        ("Frete: R$ 19,90", "19.90"),
        ("Grátis", "0.00"),
        ("grátis", "0.00"),
        ("Gratis", "0.00"),
        ("Frete grátis", "0.00"),
        ("FRETE GRÁTIS", "0.00"),
        ("Frete Grátis!", "0.00"),
        ("Sem custo", "0.00"),
    ],
)
def test_a_fee_is_an_amount_or_a_free_shipping_word_and_nothing_else(text: str, fee: str) -> None:
    assert fee_of(text) == Money.of(fee)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "R$ 0,00",
        "R$0,00",
        "R$ 0",
        "consulte",
        "a partir de",
        "4 dias úteis",
        "Frete grátis acima de R$ 999,00",
        "Frete grátis para compras acima de R$ 200",
        "R$ 39,90 ou R$ 59,90",
        "R$ -5,00",
        "39,90 reais",
        "Indisponível",
    ],
)
def test_anything_else_is_no_fee_and_zero_is_never_inferred(text: str) -> None:
    assert fee_of(text) is None


@pytest.mark.parametrize(
    ("text", "days"),
    [
        ("4 dias úteis", 4),
        ("1 dia útil", 1),
        ("Entrega em até 4 dias úteis", 4),
        ("entrega em ate 4 dias uteis", 4),
        ("de 3 a 6 dias úteis", 6),
        ("3 a 6 dias úteis", 6),
        ("3-6 dias úteis", 6),
        ("3 e 6 dias úteis", 6),
        ("chega em 10 dias úteis", 10),
        ("  4   dias   úteis  ", 4),
        ("Receba em 2 dias úteis após a confirmação", 2),
    ],
)
def test_business_days_are_read_and_a_range_gives_the_later_day(text: str, days: int) -> None:
    assert business_days_of(text) == days


@pytest.mark.parametrize(
    "text",
    ["", "4 dias", "4 dias corridos", "em até 4 dias", "amanhã", "R$ 39,90", "dias úteis", "úteis 4"],
)
def test_days_that_the_page_does_not_state_in_business_days_are_not_taken(text: str) -> None:
    assert business_days_of(text) is None


@pytest.mark.parametrize(
    "text",
    [
        "Não entregamos neste CEP",
        "não entregamos neste cep",
        "Nao entregamos neste CEP",
        "Não realizamos entregas para este CEP",
        "Não há entrega para o CEP informado",
        "Indisponível para este CEP",
        "Sem entrega para o CEP 70000-001",
    ],
)
def test_the_refusals_to_deliver_are_recognized(text: str) -> None:
    assert says_not_delivered(text)


@pytest.mark.parametrize("text", ["", "R$ 39,90", "Entregamos em todo o Brasil", "Frete grátis", "CEP inválido"])
def test_other_texts_are_not_a_refusal(text: str) -> None:
    assert not says_not_delivered(text)
