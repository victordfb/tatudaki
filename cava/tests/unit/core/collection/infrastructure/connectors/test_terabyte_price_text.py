import re
from collections import Counter
from typing import cast

import pytest

from cava.core.collection.infrastructure.connectors.terabyte.terabyte_price_text import TextPrices, prices_in_text
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok

MEMBERS = re.compile(r"\bclube\b", re.IGNORECASE)
AMOUNT, PRICE = "R$ 1.149,90", Money.of("1149.90")
NOTHING = TextPrices(None, None)
INSTALMENT, INSTALMENT_PRICE = "R$ 95,83", Money.of("95.83")


def prices(*blocks: str) -> TextPrices:
    result = prices_in_text(blocks, MEMBERS)
    assert isinstance(result, Ok), result
    return result.value


def problem(*blocks: str) -> str:
    result = prices_in_text(blocks, MEMBERS)
    assert isinstance(result, Err), result
    return result.error


def in_one_block_and_in_two(text_after: str) -> list[tuple[str, ...]]:
    return [(f"{AMOUNT} {text_after}",), (AMOUNT, text_after)]


@pytest.mark.parametrize(
    "text",
    [
        "no PIX",
        "via PIX",
        "com PIX",
        "pelo pix",
        "à vista no PIX",
        "À VISTA NO PIX",
        "à vista com 15% de desconto no PIX",
        "à vista com 12,5% de desconto via PIX",
        "com 15% de desconto no PIX",
        "(à vista no PIX)",
        "à vista, no PIX",
        "no boleto ou PIX",
        "à vista no boleto ou PIX",
        "à vista no boleto/PIX",
        "à vista no boleto e PIX",
        "à vista com 15% de desconto no boleto ou PIX",
        "no PIX ou cartão",
    ],
)
def test_an_amount_paid_by_pix_is_the_pix_price(text: str) -> None:
    for blocks in in_one_block_and_in_two(text):
        assert prices(*blocks) == TextPrices(None, PRICE)


@pytest.mark.parametrize(
    "text",
    [
        "no cartão",
        "com cartão",
        "no cartão de crédito",
        "à vista no cartão",
        "em 1x no cartão",
        "à vista em 1x no cartão",
        "no cartão ou com desconto no PIX",
    ],
)
def test_an_amount_paid_by_card_is_the_regular_card_price(text: str) -> None:
    for blocks in in_one_block_and_in_two(text):
        assert prices(*blocks) == TextPrices(PRICE, None)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "à vista no boleto",
        "à vista com 5% de desconto no boleto",
        "no boleto",
        "em até 12x",
        "em até 12x no cartão",
        "sem juros",
        "de desconto no PIX",
        "15% de desconto no PIX",
        "no PIXEL",
        "e frete grátis no PIX",
        "no cartão com juros",
        "no PIX com juros",
    ],
)
def test_an_amount_with_another_text_is_ignored(text: str) -> None:
    for blocks in in_one_block_and_in_two(text):
        assert prices(*blocks) == NOTHING


@pytest.mark.parametrize("text", ["à vista", "À vista", "à vista ou em até 12x no cartão", "à vista com desconto"])
def test_an_a_vista_price_that_does_not_say_how_it_is_paid_is_a_problem(text: str) -> None:
    for blocks in in_one_block_and_in_two(text):
        assert "à vista" in problem(*blocks)


@pytest.mark.parametrize(
    "text_before",
    [
        "12x",
        "12x de",
        "12 x de",
        "em até 12x de",
        "1x de",  # read by the rule that every source shares
        "12 parcelas de",
        "Economize",
        "ECONOMIZE:",
        "Economia de",
        "Desconto de",
    ],
)
@pytest.mark.parametrize("payment", ["no cartão", "no PIX", "à vista"])
def test_instalments_and_savings_are_not_prices(text_before: str, payment: str) -> None:
    assert prices(f"{text_before} {AMOUNT} {payment}") == NOTHING
    assert prices(text_before, f"{AMOUNT} {payment}") == NOTHING
    assert prices(f"{text_before} {AMOUNT}", payment) == NOTHING
    assert prices(text_before, AMOUNT, payment) == NOTHING


@pytest.mark.parametrize(
    "blocks",
    [
        ("12x sem juros de R$ 95,83 no cartão",),
        ("R$ 1.149,90 em até 12x sem juros de R$ 95,83 no cartão",),
        ("em até 12 vezes de R$ 95,83 no cartão",),
    ],
)
def test_an_instalment_is_never_the_card_price_however_it_is_worded(blocks: tuple[str, ...]) -> None:
    """D5 and D16: the count tells an instalment, whatever stands between it and the amount."""
    assert prices(*blocks) == NOTHING


def in_every_split(text_before: str, amount: str, payment: str) -> list[tuple[str, ...]]:
    """In one block, cut in two at each word, cut around the amount, and with each word in its own block."""
    words = text_before.split()
    cut_in_two = [
        (" ".join(words[:cut]), " ".join([*words[cut:], amount, payment])) for cut in range(1, len(words) + 1)
    ]
    return [
        (f"{text_before} {amount} {payment}",),
        *cut_in_two,
        (f"{text_before} {amount}", payment),
        (text_before, amount, payment),
        (*words, amount, payment),
    ]


COUNTS_THAT_LEAD_TO_THE_AMOUNT = [
    "12x sem juros de",
    "em até 12x sem juros de",
    "12x com juros de",
    "12x no cartão sem juros de",
    "12 vezes de",
    "em até 12 vezes de",
    "12 vezes sem juros de",
    "12 parcelas sem juros de",
    "12 parcelas iguais de",
    "parcelas mensais no valor de",
    "2x sem juros de",
    "10x sem juros de",
    "21x sem juros de",
    "12 x sem juros de",
    "EM ATÉ 12X SEM JUROS DE",
    "12 VEZES DE",
    "1 parcela de",
    "12x sem juros de:",
    "12x sem juros de :",
]


@pytest.mark.parametrize("text_before", COUNTS_THAT_LEAD_TO_THE_AMOUNT)
@pytest.mark.parametrize("payment", ["no cartão", "no PIX", "à vista", ""])
def test_a_count_that_leads_to_the_amount_with_de_excludes_it(text_before: str, payment: str) -> None:
    for blocks in in_every_split(text_before, INSTALMENT, payment):
        assert prices(*blocks) == NOTHING, blocks


@pytest.mark.parametrize(
    "text_before",
    [
        "1x sem juros de",
        "1 x sem juros de",
        "01x sem juros de",
        "em até 12x sem juros. Preço de",
        "12 vezes sem juros. Preço de",
        "12x sem juros até 31 de",  # a digit stands between
        "12x sem juros, desde",  # "de" is a word of its own
    ],
)
def test_a_text_that_is_not_an_instalment_count_does_not_exclude_the_card_price(text_before: str) -> None:
    for blocks in in_every_split(text_before, INSTALMENT, "no cartão"):
        assert prices(*blocks) == TextPrices(INSTALMENT_PRICE, None), blocks


@pytest.mark.parametrize("count", ["12x", "12 vezes", "12 parcelas"])
def test_a_count_reaches_at_most_40_characters_up_to_de(count: str) -> None:
    longest = f" {'a' * 38} "

    assert len(longest) == 40
    assert prices(f"{count}{longest}de {INSTALMENT} no cartão") == NOTHING
    assert prices(f"{count}{longest}de", f"{INSTALMENT} no cartão") == NOTHING
    assert prices(f"{count} a{longest[1:]}de {INSTALMENT} no cartão") == TextPrices(INSTALMENT_PRICE, None)


COUNTS_WITHOUT_DE = [
    "12x sem juros",
    "12x com juros",
    "12x no cartão",
    "12x sem juros no cartão",
    "em até 12x sem juros no cartão de crédito",
    "12 vezes",
    "12 vezes sem juros",
    "12 parcelas",
    "parcela:",
    "Parcela",
    "12X SEM JUROS",
    "12x sem juros:",
]


@pytest.mark.parametrize("text_before", COUNTS_WITHOUT_DE)
def test_a_count_without_de_excludes_only_a_card_price(text_before: str) -> None:
    for blocks in in_every_split(text_before, INSTALMENT, "no cartão"):
        assert prices(*blocks) == NOTHING, blocks
    for blocks in in_every_split(text_before, AMOUNT, "no PIX"):
        assert prices(*blocks) == TextPrices(None, PRICE), blocks
    for blocks in in_every_split(text_before, AMOUNT, "à vista"):
        assert "à vista" in problem(*blocks), blocks


@pytest.mark.parametrize("text_before", ["1x sem juros", "1x no cartão", "12x sem juros. Total"])
def test_a_single_payment_or_a_new_sentence_is_not_a_count_without_de(text_before: str) -> None:
    for blocks in in_every_split(text_before, AMOUNT, "no cartão"):
        assert prices(*blocks) == TextPrices(PRICE, None), blocks


@pytest.mark.parametrize("payment", ["no cartão", "no PIX", "à vista"])
def test_nx_alone_excludes_the_amount_however_it_is_paid(payment: str) -> None:
    for text_before in ("12x", "em até 12x", "12 x"):
        for blocks in in_every_split(text_before, AMOUNT, payment):
            assert prices(*blocks) == NOTHING, blocks


def test_an_instalment_count_only_reaches_the_first_amount_after_it() -> None:
    assert prices(f"12x sem juros de {INSTALMENT} ou {AMOUNT} no cartão") == TextPrices(PRICE, None)
    assert prices("12 vezes de", INSTALMENT, f"{AMOUNT} no cartão") == TextPrices(PRICE, None)
    assert prices(f"12 vezes {INSTALMENT}", f"{AMOUNT} no cartão") == TextPrices(PRICE, None)


def test_a_pix_price_after_a_total_in_instalments_is_kept() -> None:
    """AC1.13: the count belongs to the amount before it."""
    assert prices("R$ 1.149,90 em até 12x sem juros", "R$ 977,42 no PIX") == TextPrices(None, Money.of("977.42"))
    assert prices("R$ 1.149,90 em até 12x sem juros R$ 977,42 no PIX") == TextPrices(None, Money.of("977.42"))


def test_a_label_in_its_own_block_belongs_to_the_amount_before_it() -> None:
    """AC1.14 and D17: a known limit, because the text does not tell the two orders apart."""
    assert prices(AMOUNT, "À vista no PIX", "R$ 977,42") == TextPrices(None, PRICE)


def test_the_text_before_an_amount_only_excludes_that_amount() -> None:
    assert prices("12x de R$ 95,83 sem juros", "R$ 1.149,90 no cartão") == TextPrices(PRICE, None)
    assert prices("Economize R$ 172,48", "R$ 977,42 no PIX") == TextPrices(None, Money.of("977.42"))
    assert prices("12x de", "R$ 95,83 R$ 1.149,90 no cartão") == TextPrices(PRICE, None)


def test_the_text_before_an_amount_may_be_split_over_several_blocks() -> None:
    assert prices("12x", "de", "R$ 95,83 no cartão") == NOTHING


def test_an_amount_is_read_only_up_to_the_next_one() -> None:
    assert prices("R$ 1.399,90 R$ 977,42 no PIX ou R$ 1.149,90 no cartão") == TextPrices(PRICE, Money.of("977.42"))
    assert prices("R$ 1.399,90", "R$ 977,42", "no PIX") == TextPrices(None, Money.of("977.42"))
    assert prices("R$ 1.149,90 no cartão ou R$ 1.300,00 com juros") == TextPrices(PRICE, None)


def test_an_amount_does_not_reach_past_the_next_block() -> None:
    assert prices(AMOUNT, "Em estoque", "no PIX") == NOTHING


def test_a_label_before_an_amount_is_not_the_payment_of_the_one_before_it() -> None:
    assert prices("R$ 1.399,90", "No PIX: R$ 977,42") == NOTHING


LABELS_OF_THE_NEXT_AMOUNT = [
    "No PIX:",
    "No PIX :",
    "No PIX à vista:",
    "À vista no PIX:",
    "À VISTA NO PIX COM DESCONTO:",
    "No PIX (15% de desconto):",
    "No boleto ou PIX à vista:",
    "No cartão:",
    "No cartão de crédito:",
    "À vista no cartão de crédito:",
    "Em 1x no cartão de crédito:",
    "À vista:",
    "À vista com desconto:",
]


@pytest.mark.parametrize("label", LABELS_OF_THE_NEXT_AMOUNT)
def test_a_colon_after_the_payment_makes_it_the_label_of_the_next_amount(label: str) -> None:
    """REV-1: 1.399,90 may be an old price, so it must not become the PIX or the card price."""
    for blocks in (
        (f"R$ 1.399,90 {label} R$ 977,42",),
        (f"R$ 1.399,90 {label}", "R$ 977,42"),
        ("R$ 1.399,90", f"{label} R$ 977,42"),
        ("R$ 1.399,90", label, "R$ 977,42"),
    ):
        assert prices(*blocks) == NOTHING, blocks


def test_a_label_split_between_two_blocks_is_still_a_label() -> None:
    assert prices("R$ 1.399,90 à vista", "no PIX: R$ 977,42") == NOTHING
    assert prices("R$ 1.399,90 no", "cartão de crédito: R$ 977,42") == NOTHING


def test_an_amount_after_a_label_may_still_say_how_it_is_paid() -> None:
    assert prices("R$ 1.399,90", "À vista: R$ 977,42 no PIX") == TextPrices(None, Money.of("977.42"))
    assert prices("R$ 1.399,90", "No cartão de crédito: R$ 1.149,90 no cartão") == TextPrices(PRICE, None)


@pytest.mark.parametrize(
    ("blocks", "expected"),
    [
        (("R$ 1.149,90 no cartão", "Frete: R$ 20,00"), TextPrices(PRICE, None)),
        (("R$ 1.149,90 no PIX", "Frete: R$ 20,00"), TextPrices(None, PRICE)),
        (("R$ 1.149,90 no PIX", "Código: 21621"), TextPrices(None, PRICE)),
        ((AMOUNT, "no PIX. Frete: grátis"), TextPrices(None, PRICE)),
        ((AMOUNT, "no PIX", "Frete: grátis"), TextPrices(None, PRICE)),
        (("R$ 1.149,90 no cartão. Frete: R$ 20,00",), TextPrices(PRICE, None)),
        (("R$ 1.149,90 no PIX", "No cartão de crédito: R$ 1.399,90"), TextPrices(None, PRICE)),
        (("R$ 1.149,90 no cartão", "No PIX à vista: R$ 977,42"), TextPrices(PRICE, None)),
        (("R$ 1.149,90 no PIX R$ 20,00 frete: normal",), TextPrices(None, PRICE)),
        (("PIX: R$ 1.149,90 no PIX",), TextPrices(None, PRICE)),
    ],
)
def test_a_colon_about_something_else_does_not_hide_the_price(blocks: tuple[str, ...], expected: TextPrices) -> None:
    """Only a colon in the block of the payment, before a full stop or the next amount, makes a label."""
    assert prices(*blocks) == expected


def test_an_a_vista_price_before_another_block_with_a_colon_is_still_a_problem() -> None:
    assert "à vista" in problem(f"{AMOUNT} à vista", "Frete: R$ 20,00")


@pytest.mark.parametrize("payment", ["no PIX (economia: 15%)", "no cartão (parcelamento: consulte)"])
def test_a_colon_in_the_sentence_of_the_payment_hides_a_true_price(payment: str) -> None:
    """A known limit in Q37: the price is missing, never wrong."""
    for blocks in in_one_block_and_in_two(payment):
        assert prices(*blocks) == NOTHING


@pytest.mark.parametrize(("payment", "named"), [("PIX", "PIX"), ("cartão", "card")])
def test_two_different_prices_of_one_kind_are_a_problem(payment: str, named: str) -> None:
    assert named in problem(f"{AMOUNT} no {payment}", f"R$ 1.149,91 no {payment}")


def test_the_same_price_twice_is_one_price() -> None:
    assert prices("R$ 1.149,90 no cartão", "R$ 1149,90 no cartão") == TextPrices(PRICE, None)


@pytest.mark.parametrize("payment", ["no PIX", "no cartão", "à vista"])
def test_member_prices_are_ignored(payment: str) -> None:
    assert prices(f"Clube: {AMOUNT} {payment}") == NOTHING
    assert prices(f"{AMOUNT} {payment} para o CLUBE") == NOTHING
    assert prices(AMOUNT, f"{payment} para o clube") == NOTHING


def test_a_member_price_in_the_next_block_does_not_hide_this_one() -> None:
    assert prices(f"{AMOUNT} no PIX", "Clube paga R$ 929,90 no PIX") == TextPrices(None, PRICE)


def test_a_member_programme_hides_every_amount_of_its_block_and_no_other() -> None:
    member_block = f"{AMOUNT} no PIX, R$ 929,90 no PIX, R$ 999,90 no cartão para o clube"

    assert prices(member_block) == NOTHING
    assert prices(member_block, "R$ 977,42 no PIX") == TextPrices(None, Money.of("977.42"))
    assert prices("R$ 977,42 no PIX", member_block) == TextPrices(None, Money.of("977.42"))


class CountedSearches:
    """Stands in for the member pattern and counts how often each block, known by its "#n", is searched."""

    def __init__(self) -> None:
        self.by_block: Counter[str] = Counter()

    def search(self, text: str) -> None:
        self.by_block.update(re.findall("#[0-9]+", text) or ["no block"])


@pytest.mark.parametrize("amounts", [1, 2, 500])
@pytest.mark.parametrize("payment", ["no PIX", "no cartão"])
def test_member_words_are_searched_at_most_twice_in_a_block(amounts: int, payment: str) -> None:
    """AC1.15. The last amount of each block is paid as the next block says, so that one is searched too."""
    member_words = CountedSearches()
    blocks = tuple(f"{payment} #{n} " + f"{AMOUNT} {payment} " * (amounts - 1) + AMOUNT for n in range(3))

    result = prices_in_text(blocks, cast(re.Pattern[str], member_words))

    assert result == Ok(TextPrices(None, PRICE) if payment == "no PIX" else TextPrices(PRICE, None))
    assert member_words.by_block == {"#0": 1, "#1": 2, "#2": 2}


@pytest.mark.parametrize("amount", ["0", "0,00", "1.000.000.000,00", "1000000000", "1.14", "12,345"])
def test_an_impossible_amount_is_absent(amount: str) -> None:
    assert prices(f"R$ {amount} no PIX") == NOTHING


@pytest.mark.parametrize(
    ("amount", "expected"),
    [("977,42", "977.42"), ("977", "977.00"), ("1149,90", "1149.90"), ("999.999.999,99", "999999999.99")],
)
def test_amounts_are_exact(amount: str, expected: str) -> None:
    assert prices(f"R$ {amount} no PIX").pix == Money.of(expected)
    assert prices(f"R${amount} no PIX").pix == Money.of(expected)
