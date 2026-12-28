from datetime import UTC, datetime

from cava.desktop.messages import ANSWER_CONFIRMATION
from cava.desktop.review_queue_model import ReviewRowModel, build_review_rows
from tests.desktop_review_world import ITEM_1, ITEM_2, OPENED, P1, P2, SN770, a_candidate, a_review_item

NAMES = {"mercado-livre": "Mercado Livre"}


def one_row(**overrides: object) -> ReviewRowModel:
    return build_review_rows((a_review_item(**overrides),), NAMES)[0]  # type: ignore[arg-type]


def test_rows_keep_the_order_returned_and_show_the_opening_time_in_sao_paulo() -> None:
    later = datetime(2026, 12, 28, 13, 0, tzinfo=UTC)
    rows = build_review_rows(
        (
            a_review_item("A", ITEM_1, opened_at=OPENED),
            a_review_item("B", ITEM_2, opened_at=later),
        ),
        NAMES,
    )

    assert [row.title for row in rows] == ["A", "B"]
    assert rows[0].opened_text == "28/12/2026 09:00"
    assert rows[1].opened_text == "28/12/2026 10:00"


def test_no_items_give_no_rows() -> None:
    assert build_review_rows((), NAMES) == ()


def test_the_codes_are_shown_as_the_page_shows_them_and_the_missing_ones_are_left_out() -> None:
    row = one_row(gtin="7891234567895", brand="WD", model="SN770", mpn=None)

    assert row.codes_text == "EAN 7891234567895; Marca WD; Modelo SN770"
    assert "MPN" not in row.codes_text


def test_all_four_codes_are_listed_in_order() -> None:
    row = one_row(gtin="1", brand="B", model="M", mpn="X")

    assert row.codes_text == "EAN 1; Marca B; Modelo M; MPN X"


def test_a_listing_without_codes_says_so() -> None:
    assert one_row().codes_text == "sem códigos"


def test_candidates_show_the_reason_in_pt_br() -> None:
    row = one_row(
        candidates=(
            a_candidate(reason="EAN"),
            a_candidate(reason="MPN", product_id=P2),
            a_candidate(reason="TEXT", similarity=92),
            a_candidate(reason="ANSWER"),
        )
    )

    assert [line.text for line in row.candidates] == [
        f"{SN770} — por EAN",
        f"{SN770} — por MPN",
        f"{SN770} — por texto (92%)",
        f"{SN770} — resposta anterior",
    ]


def test_a_text_candidate_without_a_similarity_never_shows_none() -> None:
    row = one_row(candidates=(a_candidate(reason="TEXT", similarity=None),))

    assert row.candidates[0].text == f"{SN770} — por texto"
    assert "None" not in row.candidates[0].text


def test_the_full_candidate_name_is_kept_next_to_the_full_title() -> None:
    row = one_row(title="Kit SSD WD Black SN770 1TB + cabo", candidates=(a_candidate(name=SN770),))

    assert row.title == "Kit SSD WD Black SN770 1TB + cabo"
    assert row.candidates[0].name == SN770


def test_the_source_shows_its_display_name_and_falls_back_to_the_id() -> None:
    assert one_row().source_name == "Mercado Livre"
    assert one_row(source="outra-loja").source_name == "outra-loja"


def test_the_summary_names_the_listing_and_the_source() -> None:
    assert one_row().summary == "MLB123 — Mercado Livre"


def test_the_address_is_kept_for_opening_the_listing() -> None:
    assert one_row(url="https://example.test/x").url == "https://example.test/x"


def test_each_candidate_gets_a_same_option_then_none_of_these_then_new_and_ignore() -> None:
    row = one_row(candidates=(a_candidate(name="Um", product_id=P1), a_candidate(name="Dois", product_id=P2)))

    assert [(o.kind, o.label, o.product_id) for o in row.options] == [
        ("same", "Mesmo produto que Um", P1),
        ("same", "Mesmo produto que Dois", P2),
        ("different", "Nenhum destes", None),
        ("new", "Produto novo", None),
        ("ignore", "Ignorar anúncio", None),
    ]


def test_without_candidates_only_new_and_ignore_are_offered() -> None:
    row = one_row(title="MLB555", candidates=())

    assert [option.label for option in row.options] == ["Produto novo", "Ignorar anúncio"]
    assert [option.kind for option in row.options] == ["new", "ignore"]


def test_every_answer_asks_for_a_confirmation_that_says_it_is_remembered() -> None:
    row = one_row()

    for option in row.options:
        assert "até os códigos do anúncio mudarem" in option.confirmation
        assert option.confirmation == ANSWER_CONFIRMATION.format(label=option.label)


def test_the_done_text_of_each_answer_says_what_happened() -> None:
    row = one_row(candidates=(a_candidate(name="P1", product_id=P1),))
    by_kind = {option.kind: option.done_text for option in row.options}

    assert by_kind["same"] == "MLB123 vinculado a P1"
    assert by_kind["different"] == "MLB123: nenhum destes"
    assert by_kind["new"] == "MLB123: criado produto novo"
    assert by_kind["ignore"] == "MLB123: anúncio ignorado"
