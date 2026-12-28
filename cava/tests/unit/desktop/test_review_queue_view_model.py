import pytest

from cava.core.collection.application.queries.list_sources_health import ListSourcesHealth
from cava.core.identification.application.commands.answer_review_item import (
    AnswerReviewItem,
    InvalidReviewAnswer,
    ProductNotFound,
    ReviewItemClosed,
    ReviewItemNotFound,
    ReviewItemOutdated,
)
from cava.core.identification.application.queries.list_review_items import ListReviewItems
from cava.core.shared_kernel.result import Err
from cava.desktop.dispatcher import ImmediateDispatcher
from cava.desktop.messages import UNEXPECTED_ERROR
from cava.desktop.review_queue_view_model import ReviewQueueViewModel
from tests.desktop_review_world import (
    ITEM_1,
    ITEM_2,
    P1,
    ManualDispatcher,
    a_candidate,
    a_review_item,
    a_source,
)
from tests.desktop_world import FakeMediator, Recorder

SOURCES = (a_source("mercado-livre", "Mercado Livre"),)


def an_item(title: str = "MLB123", item_id=ITEM_1, **kwargs):  # type: ignore[no-untyped-def]
    return a_review_item(title, item_id, candidates=(a_candidate(name="P1", product_id=P1),), **kwargs)


def build(*reads: tuple[object, ...]) -> tuple[ReviewQueueViewModel, FakeMediator]:
    mediator = FakeMediator().reply(ListReviewItems, *reads).reply(ListSourcesHealth, SOURCES)
    return ReviewQueueViewModel(mediator, ImmediateDispatcher()), mediator


def option_of(view_model: ReviewQueueViewModel, kind: str):  # type: ignore[no-untyped-def]
    row = view_model.selected_row
    assert row is not None
    return next(option for option in row.options if option.kind == kind)


def test_nothing_is_sent_at_construction() -> None:
    view_model, mediator = build(())

    assert mediator.sent == []
    assert view_model.state == "idle"
    assert view_model.rows == ()
    assert view_model.selected is None


def test_refresh_reads_the_queue_then_the_source_names() -> None:
    view_model, mediator = build((an_item(),))

    view_model.refresh()

    assert mediator.sent_types() == [ListReviewItems, ListSourcesHealth]
    assert view_model.state == "ready"
    assert [(row.title, row.source_name) for row in view_model.rows] == [("MLB123", "Mercado Livre")]
    assert view_model.selected == ITEM_1


def test_the_first_row_is_selected_and_the_order_returned_is_kept() -> None:
    view_model, _ = build((an_item("A", ITEM_1), an_item("B", ITEM_2)))

    view_model.refresh()

    assert [row.title for row in view_model.rows] == ["A", "B"]
    assert view_model.selected == ITEM_1


def test_a_failed_name_read_falls_back_to_the_source_id() -> None:
    view_model, mediator = build((an_item(),))
    mediator.reply(ListSourcesHealth, Err(InvalidReviewAnswer("x")))

    view_model.refresh()

    assert view_model.state == "ready"
    assert view_model.rows[0].source_name == "mercado-livre"


def test_an_unexpected_failure_of_the_name_read_falls_back_too() -> None:
    view_model, mediator = build((an_item(),))
    mediator.reply(ListSourcesHealth, RuntimeError("boom"))

    view_model.refresh()

    assert view_model.rows[0].source_name == "mercado-livre"


def test_an_empty_queue_is_ready_with_no_selection() -> None:
    view_model, _ = build(())

    view_model.refresh()

    assert view_model.state == "ready"
    assert view_model.rows == ()
    assert view_model.selected is None


def test_select_ignores_an_unknown_item_and_accepts_none() -> None:
    view_model, _ = build((an_item("A", ITEM_1), an_item("B", ITEM_2)))
    view_model.refresh()

    view_model.select(ITEM_2)
    assert view_model.selected == ITEM_2
    view_model.select(P1)
    assert view_model.selected == ITEM_2
    view_model.select(None)
    assert view_model.selected is None


def test_listeners_are_told_about_every_change() -> None:
    view_model, _ = build((an_item(),))
    recorder = Recorder()
    view_model.add_listener(recorder)

    view_model.refresh()

    assert len(recorder.calls) >= 2


def test_a_failed_read_keeps_the_previous_rows_and_shows_a_pt_br_message() -> None:
    view_model, mediator = build((an_item(),))
    view_model.refresh()
    mediator.reply(ListReviewItems, Err(InvalidReviewAnswer("boom in english")))

    view_model.refresh()

    assert view_model.state == "error"
    assert [row.title for row in view_model.rows] == ["MLB123"]
    assert view_model.message == "A resposta não vale para este item."
    assert "english" not in (view_model.message or "")


def test_an_unexpected_exception_while_reading_shows_the_unexpected_message(caplog: pytest.LogCaptureFixture) -> None:
    view_model, mediator = build(())
    mediator.reply(ListReviewItems, RuntimeError("boom"))

    view_model.refresh()

    assert view_model.state == "error"
    assert view_model.message == UNEXPECTED_ERROR


def test_a_missing_handler_shows_the_unexpected_message() -> None:
    mediator = FakeMediator()
    view_model = ReviewQueueViewModel(mediator, ImmediateDispatcher())

    view_model.refresh()

    assert view_model.message == UNEXPECTED_ERROR


def test_answering_same_sends_the_product_then_reads_only_the_queue_again() -> None:
    view_model, mediator = build((an_item(),), ())
    view_model.refresh()
    mediator.sent.clear()
    mediator.reply(AnswerReviewItem, object())

    view_model.answer(option_of(view_model, "same"))

    assert mediator.sent == [AnswerReviewItem(ITEM_1, "same", P1), ListReviewItems()]
    assert view_model.rows == ()
    assert view_model.selected is None
    assert view_model.message == "MLB123 vinculado a P1"
    assert view_model.state == "ready"


@pytest.mark.parametrize(
    ("kind", "text"),
    [
        ("different", "MLB123: nenhum destes"),
        ("new", "MLB123: criado produto novo"),
        ("ignore", "MLB123: anúncio ignorado"),
    ],
)
def test_the_other_answers_send_no_product(kind: str, text: str) -> None:
    view_model, mediator = build((an_item(),), ())
    view_model.refresh()
    mediator.reply(AnswerReviewItem, object())

    view_model.answer(option_of(view_model, kind))

    assert mediator.sent_of(AnswerReviewItem) == [AnswerReviewItem(ITEM_1, kind, None)]  # type: ignore[arg-type]
    assert view_model.message == text


def test_after_an_answer_the_selection_moves_to_the_next_item() -> None:
    view_model, mediator = build((an_item("A", ITEM_1), an_item("B", ITEM_2)), (an_item("B", ITEM_2),))
    view_model.refresh()
    mediator.reply(AnswerReviewItem, object())

    view_model.answer(option_of(view_model, "new"))

    assert [row.title for row in view_model.rows] == ["B"]
    assert view_model.selected == ITEM_2


def test_the_selection_stays_when_the_selected_item_is_still_there() -> None:
    view_model, mediator = build((an_item("A", ITEM_1), an_item("B", ITEM_2)), (an_item("A", ITEM_1),))
    view_model.refresh()
    view_model.select(ITEM_2)
    mediator.reply(AnswerReviewItem, object())

    view_model.answer(option_of(view_model, "new"))

    assert view_model.selected == ITEM_1


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (ReviewItemOutdated(ITEM_1), "Os códigos do anúncio mudaram; a pergunta foi atualizada."),
        (ReviewItemClosed(ITEM_1), "O item já foi respondido; a fila foi atualizada."),
        (ReviewItemNotFound(ITEM_1), "O item de revisão não existe mais; a fila foi atualizada."),
    ],
)
def test_a_stale_answer_shows_why_and_reads_the_queue_again(error: object, message: str) -> None:
    view_model, mediator = build((an_item(),), ())
    view_model.refresh()
    mediator.sent.clear()
    mediator.reply(AnswerReviewItem, Err(error))

    view_model.answer(option_of(view_model, "same"))

    assert mediator.sent_types() == [AnswerReviewItem, ListReviewItems]
    assert view_model.rows == ()
    assert view_model.message == message


@pytest.mark.parametrize("error", [ProductNotFound(P1), InvalidReviewAnswer("nope")])
def test_other_refusals_show_the_message_and_keep_the_queue_and_selection(error: object) -> None:
    view_model, mediator = build((an_item(),))
    view_model.refresh()
    mediator.sent.clear()
    mediator.reply(AnswerReviewItem, Err(error))

    view_model.answer(option_of(view_model, "same"))

    assert mediator.sent_types() == [AnswerReviewItem]
    assert view_model.state == "error"
    assert [row.title for row in view_model.rows] == ["MLB123"]
    assert view_model.selected == ITEM_1
    assert view_model.message in {"O produto escolhido não existe.", "A resposta não vale para este item."}


def test_an_unexpected_exception_while_answering_shows_the_unexpected_message_and_keeps_the_queue() -> None:
    view_model, mediator = build((an_item(),))
    view_model.refresh()
    mediator.reply(AnswerReviewItem, RuntimeError("boom"))

    view_model.answer(option_of(view_model, "new"))

    assert view_model.message == UNEXPECTED_ERROR
    assert view_model.state == "error"
    assert len(view_model.rows) == 1


def test_answering_with_nothing_selected_sends_nothing() -> None:
    view_model, mediator = build((an_item(),))
    view_model.refresh()
    option = option_of(view_model, "new")
    view_model.select(None)
    mediator.sent.clear()

    view_model.answer(option)

    assert mediator.sent == []


def test_a_second_answer_while_one_is_in_flight_is_ignored() -> None:
    dispatcher = ManualDispatcher()
    mediator = FakeMediator().reply(ListReviewItems, (an_item(),), ()).reply(ListSourcesHealth, SOURCES)
    mediator.reply(AnswerReviewItem, object())
    view_model = ReviewQueueViewModel(mediator, dispatcher)
    view_model.refresh()
    dispatcher.finish_all()
    option = option_of(view_model, "new")

    view_model.answer(option)
    assert view_model.state == "answering"
    view_model.answer(option)
    dispatcher.finish_all()

    assert len(mediator.sent_of(AnswerReviewItem)) == 1


def test_a_read_that_arrives_after_a_newer_one_never_overwrites_it() -> None:
    dispatcher = ManualDispatcher()
    mediator = FakeMediator().reply(ListReviewItems, (an_item("NEW", ITEM_2),), (an_item("OLD", ITEM_1),))
    mediator.reply(ListSourcesHealth, SOURCES)
    view_model = ReviewQueueViewModel(mediator, dispatcher)

    view_model.refresh()
    view_model.refresh()
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert [row.title for row in view_model.rows] == ["NEW"]
    assert view_model.state == "ready"


def test_a_late_failure_of_an_older_read_does_not_replace_a_newer_success() -> None:
    dispatcher = ManualDispatcher()
    mediator = FakeMediator().reply(ListReviewItems, (an_item("NEW"),), Err(InvalidReviewAnswer("late")))
    mediator.reply(ListSourcesHealth, SOURCES)
    view_model = ReviewQueueViewModel(mediator, dispatcher)

    view_model.refresh()
    view_model.refresh()
    dispatcher.finish(1)
    dispatcher.finish(0)

    assert view_model.state == "ready"
    assert view_model.message is None
    assert [row.title for row in view_model.rows] == ["NEW"]


def test_the_refresh_after_an_answer_does_not_read_the_names_again() -> None:
    view_model, mediator = build((an_item(),), ())
    view_model.refresh()
    mediator.reply(AnswerReviewItem, object())

    view_model.answer(option_of(view_model, "new"))

    assert len(mediator.sent_of(ListSourcesHealth)) == 1


def answered_then_refreshed() -> tuple[ReviewQueueViewModel, ManualDispatcher, str]:
    dispatcher = ManualDispatcher()
    reads = ((an_item("A", ITEM_1), an_item("B", ITEM_2)), (an_item("B", ITEM_2),))
    mediator = FakeMediator().reply(ListReviewItems, *reads)
    mediator.reply(ListSourcesHealth, SOURCES).reply(AnswerReviewItem, object())
    view_model = ReviewQueueViewModel(mediator, dispatcher)
    view_model.refresh()
    dispatcher.finish_all()
    option = option_of(view_model, "new")
    view_model.answer(option)
    dispatcher.finish(0)
    return view_model, dispatcher, option.done_text


def test_a_refresh_that_supersedes_the_post_answer_reload_still_shows_the_answer_text() -> None:
    view_model, dispatcher, done_text = answered_then_refreshed()

    view_model.refresh()
    dispatcher.finish(0)
    dispatcher.finish(0)

    assert view_model.state == "ready"
    assert view_model.message == done_text


def test_a_later_plain_refresh_clears_the_carried_message() -> None:
    view_model, dispatcher, done_text = answered_then_refreshed()
    view_model.refresh()
    dispatcher.finish_all()
    assert view_model.message == done_text

    view_model.refresh()
    dispatcher.finish_all()

    assert view_model.message is None


def test_a_new_answer_clears_the_carried_message() -> None:
    view_model, dispatcher, _ = answered_then_refreshed()
    view_model.answer(option_of(view_model, "new"))
    assert view_model.message is None
    assert view_model._carried_message is None
    dispatcher.finish_all()


def test_a_new_answer_while_a_superseded_reload_is_pending_drops_the_carried_message() -> None:
    view_model, dispatcher, done_text = answered_then_refreshed()
    view_model.refresh()
    dispatcher.finish(1)
    assert view_model.message == done_text

    view_model.answer(option_of(view_model, "new"))

    assert view_model.message is None
    assert view_model._carried_message is None
