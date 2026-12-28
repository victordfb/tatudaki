import dataclasses
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from cava.core.identification.domain.match_decision import MatchBasis
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.review_item import (
    AnswerKind,
    JudgedCodes,
    ReviewAnswer,
    ReviewCandidate,
    ReviewItem,
    ReviewStatus,
)
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

EAN_1, EAN_2 = "0730143314442", "4006381333931"
NOW = datetime(2026, 12, 27, 11, 0, tzinfo=UTC)
LATER = NOW + timedelta(hours=1)
P1, P2 = ProductId.new(), ProductId.new()
BY_TEXT, BY_EAN = ReviewCandidate(P1, MatchBasis.TEXT, 66), ReviewCandidate(P2, MatchBasis.EAN)
IGNORE = ReviewAnswer(AnswerKind.IGNORE)


def codes(gtin: str | None = None, mpn: str | None = None) -> JudgedCodes:
    return JudgedCodes.from_texts(gtin, mpn)


def an_item(judged: JudgedCodes | None = None) -> ReviewItem:
    return ReviewItem.opened(uuid.uuid7(), judged or codes(EAN_1), (BY_TEXT,), NOW)


def test_a_new_item_is_open_with_its_own_id_and_business_time() -> None:
    one, two = an_item(), an_item()

    assert one.is_open
    assert (one.status, one.answer, one.closed_at) == (ReviewStatus.OPEN, None, None)
    assert one.item_id != two.item_id
    assert one.item_id.value.version == 7
    assert (one.opened_at, one.opened_at.tzinfo) == (NOW, BUSINESS_TIME_ZONE)


def test_an_update_keeps_the_id_and_the_opening_time() -> None:
    item = an_item()

    updated = item.updated(codes(EAN_2), (BY_EAN, BY_TEXT))

    assert updated == dataclasses.replace(item, codes=codes(EAN_2), candidates=(BY_EAN, BY_TEXT))


@pytest.mark.parametrize(
    "answer", [ReviewAnswer(AnswerKind.SAME, P2), ReviewAnswer(AnswerKind.NEW, P2), IGNORE], ids=str
)
def test_an_answer_closes_the_item(answer: ReviewAnswer) -> None:
    item = an_item()

    answered = item.answered(answer, LATER)

    assert answered == dataclasses.replace(item, status=ReviewStatus.ANSWERED, answer=answer, closed_at=LATER)
    assert not answered.is_open
    assert answered.closed_at is not None
    assert answered.closed_at.tzinfo is BUSINESS_TIME_ZONE


def test_a_withdrawn_item_has_no_answer() -> None:
    withdrawn = an_item().withdrawn(LATER)

    assert (withdrawn.status, withdrawn.answer, withdrawn.closed_at) == (ReviewStatus.WITHDRAWN, None, LATER)


@pytest.mark.parametrize("closed", [an_item().withdrawn(LATER), an_item().answered(IGNORE, LATER)])
@pytest.mark.parametrize(
    "change",
    [
        lambda item: item.updated(codes(), ()),
        lambda item: item.answered(IGNORE, LATER),
        lambda item: item.withdrawn(LATER),
    ],
    ids=["update", "answer", "withdraw"],
)
def test_a_closed_item_never_changes(closed: ReviewItem, change: Callable[[ReviewItem], ReviewItem]) -> None:
    with pytest.raises(ValueError, match="is closed"):
        change(closed)


def test_an_item_that_contradicts_itself_is_refused() -> None:
    item = an_item()

    with pytest.raises(ValueError, match="same candidate twice"):
        item.updated(codes(), (BY_TEXT, ReviewCandidate(P1, MatchBasis.EAN)))
    with pytest.raises(ValueError, match="closing time"):
        dataclasses.replace(item, closed_at=LATER)
    with pytest.raises(ValueError, match="closing time"):
        dataclasses.replace(item, status=ReviewStatus.WITHDRAWN)
    with pytest.raises(ValueError, match="needs an answer"):
        dataclasses.replace(item, answer=IGNORE)
    with pytest.raises(ValueError, match="needs an answer"):
        dataclasses.replace(item, status=ReviewStatus.ANSWERED, closed_at=LATER)


@pytest.mark.parametrize(
    ("reason", "similarity"),
    [(MatchBasis.TEXT, None), (MatchBasis.EAN, 90), (MatchBasis.MPN, 90), (MatchBasis.ANSWER, 0)],
)
def test_only_a_text_candidate_has_a_similarity(reason: MatchBasis, similarity: int | None) -> None:
    with pytest.raises(ValueError, match="similarity"):
        ReviewCandidate(P1, reason, similarity)


@pytest.mark.parametrize(
    ("kind", "product_id"),
    [(AnswerKind.SAME, None), (AnswerKind.NEW, None), (AnswerKind.DIFFERENT, P1), (AnswerKind.IGNORE, P1)],
)
def test_an_answer_has_a_product_only_when_it_links(kind: AnswerKind, product_id: ProductId | None) -> None:
    with pytest.raises(ValueError, match="product"):
        ReviewAnswer(kind, product_id)


@pytest.mark.parametrize(
    ("earlier", "now", "changed"),
    [
        (codes(), codes(), False),
        (codes(EAN_1, "100-1"), codes(EAN_1, "100-1"), False),
        (codes("730143314442"), codes("0730143314442"), False),
        (codes(None, "100-1b"), codes(None, "1001B"), False),
        (codes(EAN_1, "100-1"), codes(), False),  # a code that disappears says nothing new
        (codes(EAN_1), codes("0730143314443"), False),  # an invalid EAN counts as none
        (codes(), codes("0730143314443", "-"), False),
        (codes(), codes(EAN_1), True),
        (codes(), codes(None, "100-1"), True),
        (codes(EAN_1), codes(EAN_1, "100-1"), True),
        (codes(EAN_1), codes(EAN_2), True),
        (codes(None, "100-1"), codes(None, "100-2"), True),
        (codes(EAN_1, "100-1"), codes(None, "100-2"), True),
    ],
)
def test_a_code_that_appears_or_differs_is_a_change(earlier: JudgedCodes, now: JudgedCodes, changed: bool) -> None:
    assert now.changed_from(earlier) is changed


def test_missing_codes_are_completed_with_the_earlier_ones() -> None:
    assert codes(EAN_2).or_else(codes(EAN_1, "100-1")) == codes(EAN_2, "100-1")
    assert codes(None, "9").or_else(codes(EAN_1, "100-1")) == codes(EAN_1, "9")


def test_an_answer_counts_only_for_the_codes_it_judged() -> None:
    answered = an_item(codes(EAN_1)).answered(IGNORE, LATER)

    assert answered.answer_for(codes("730143314442")) == IGNORE
    assert answered.answer_for(codes(EAN_2)) is None
    assert an_item().answer_for(codes(EAN_1)) is None


def test_only_different_rejects_the_candidates_and_only_for_the_same_codes() -> None:
    item = an_item(codes(EAN_1)).updated(codes(EAN_1), (BY_TEXT, BY_EAN))
    different = item.answered(ReviewAnswer(AnswerKind.DIFFERENT), LATER)

    assert different.rejected_for(codes(EAN_1)) == {P1, P2}
    assert different.rejected_for(codes(EAN_2)) == frozenset()
    assert item.answered(IGNORE, LATER).rejected_for(codes(EAN_1)) == frozenset()
    assert item.answered(ReviewAnswer(AnswerKind.SAME, P1), LATER).rejected_for(codes(EAN_1)) == frozenset()
    assert item.rejected_for(codes(EAN_1)) == frozenset()
