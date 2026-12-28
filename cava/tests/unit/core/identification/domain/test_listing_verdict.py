"""Code decision x mark x text result x remembered answer x same or changed codes."""

from datetime import datetime
from uuid import UUID

import pytest

from cava.core.identification.domain.listing_verdict import ListingEvidence, ListingVerdict, reach_verdict
from cava.core.identification.domain.match_decision import (
    Conflict,
    Doubtful,
    Ignored,
    Linked,
    MatchBasis,
    MatchDecision,
    Unmatched,
)
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.product_text import TitleMark
from cava.core.identification.domain.review_item import (
    AnswerKind,
    JudgedCodes,
    ReviewAnswer,
    ReviewCandidate,
    ReviewItem,
)
from cava.core.identification.domain.text_match import TextCandidate, TextMatch
from cava.core.shared_kernel.clock import BUSINESS_TIME_ZONE

P1, P2, P3, P4 = (ProductId(UUID(int=number)) for number in (1, 2, 3, 4))
EAN, MPN, TEXT, ANSWER = MatchBasis.EAN, MatchBasis.MPN, MatchBasis.TEXT, MatchBasis.ANSWER
NOW = datetime(2026, 12, 27, 8, 0, tzinfo=BUSINESS_TIME_ZONE)
JUDGED, CHANGED = JudgedCodes(), JudgedCodes.from_texts("0730143314442", None)
NO_MARK: frozenset[TitleMark] = frozenset()
KIT, BUNDLE = frozenset({TitleMark.KIT}), frozenset({TitleMark.BUNDLE})
NO_TEXT = TextMatch()
CLOSE = TextMatch(None, (TextCandidate(P3, 80), TextCandidate(P4, 70)))
CONFIRMED = TextMatch(TextCandidate(P3, 95), (TextCandidate(P4, 97), TextCandidate(P3, 95)))
CONFLICT = Conflict(P1, P2)
BY_EAN_1, BY_MPN_2 = ReviewCandidate(P1, EAN), ReviewCandidate(P2, MPN)
CLOSE_ONES = (ReviewCandidate(P3, TEXT, 80), ReviewCandidate(P4, TEXT, 70))
CONFIRMED_ONES = (ReviewCandidate(P3, TEXT, 95), ReviewCandidate(P4, TEXT, 97))

SAME, NEW = ReviewAnswer(AnswerKind.SAME, P1), ReviewAnswer(AnswerKind.NEW, P1)
DIFFERENT, IGNORE = ReviewAnswer(AnswerKind.DIFFERENT), ReviewAnswer(AnswerKind.IGNORE)


def evidence(
    by_codes: Linked | Conflict | Unmatched,
    by_text: TextMatch = NO_TEXT,
    marks: frozenset[TitleMark] = NO_MARK,
    codes: JudgedCodes = JUDGED,
    bundles: frozenset[ProductId] = frozenset(),
) -> ListingEvidence:
    return ListingEvidence(codes, marks, by_codes, by_text, bundles)


def remembered(answer: ReviewAnswer, *candidates: ReviewCandidate) -> ReviewItem:
    return ReviewItem.opened(UUID(int=9), JUDGED, candidates, NOW).answered(answer, NOW)


@pytest.mark.parametrize(
    ("by_codes", "by_text", "marks", "verdict"),
    [
        (Linked(P1, EAN), CLOSE, NO_MARK, ListingVerdict(Linked(P1, EAN))),
        (Linked(P1, MPN), CONFIRMED, NO_MARK, ListingVerdict(Linked(P1, MPN))),
        (CONFLICT, CONFIRMED, NO_MARK, ListingVerdict(CONFLICT, (BY_EAN_1, BY_MPN_2))),
        (Unmatched(), CONFIRMED, NO_MARK, ListingVerdict(Linked(P3, TEXT))),
        (Unmatched(), CLOSE, NO_MARK, ListingVerdict(Doubtful(), CLOSE_ONES)),
        (Unmatched(), NO_TEXT, NO_MARK, ListingVerdict(Unmatched())),
        (Linked(P1, EAN), NO_TEXT, KIT, ListingVerdict(Linked(P1, EAN))),
        (CONFLICT, NO_TEXT, KIT, ListingVerdict(CONFLICT, (BY_EAN_1, BY_MPN_2))),
        (Unmatched(), NO_TEXT, KIT, ListingVerdict(Ignored())),
        (Unmatched(), CLOSE, KIT, ListingVerdict(Doubtful(), CLOSE_ONES)),  # products called a kit too
        (Linked(P1, EAN), NO_TEXT, BUNDLE, ListingVerdict(Ignored())),
        (CONFLICT, NO_TEXT, BUNDLE, ListingVerdict(Ignored())),
        (Unmatched(), NO_TEXT, BUNDLE, ListingVerdict(Ignored())),
        (Unmatched(), CONFIRMED, BUNDLE, ListingVerdict(Linked(P3, TEXT))),
        (Linked(P1, EAN), NO_TEXT, BUNDLE | KIT, ListingVerdict(Ignored())),
    ],
)
def test_without_an_answer_codes_come_first_then_text(
    by_codes: Linked | Conflict | Unmatched, by_text: TextMatch, marks: frozenset[TitleMark], verdict: ListingVerdict
) -> None:
    assert reach_verdict(evidence(by_codes, by_text, marks), None) == verdict


def test_codes_link_a_bundle_to_a_product_that_is_one() -> None:
    linked = evidence(Linked(P1, EAN), marks=BUNDLE, bundles=frozenset({P1}))
    conflict = evidence(CONFLICT, marks=BUNDLE, bundles=frozenset({P2}))

    assert reach_verdict(linked, None) == ListingVerdict(Linked(P1, EAN))
    assert reach_verdict(conflict, None).decision == CONFLICT


@pytest.mark.parametrize("marks", [NO_MARK, KIT, BUNDLE])
@pytest.mark.parametrize("by_text", [NO_TEXT, CLOSE, CONFIRMED])
@pytest.mark.parametrize("by_codes", [Unmatched(), Linked(P2, EAN), CONFLICT])
@pytest.mark.parametrize(
    ("answer", "decision"), [(SAME, Linked(P1, ANSWER)), (NEW, Linked(P1, ANSWER)), (IGNORE, Ignored())]
)
def test_an_answer_wins_over_everything_while_the_codes_stay(
    answer: ReviewAnswer,
    decision: MatchDecision,
    by_codes: Linked | Conflict | Unmatched,
    by_text: TextMatch,
    marks: frozenset[TitleMark],
) -> None:
    assert reach_verdict(evidence(by_codes, by_text, marks), remembered(answer)) == ListingVerdict(decision)


@pytest.mark.parametrize(
    ("by_codes", "by_text", "marks", "decision"),
    [
        (Linked(P1, EAN), NO_TEXT, NO_MARK, Unmatched()),  # P1 was rejected
        (Linked(P1, EAN), CONFIRMED, NO_MARK, Linked(P3, TEXT)),
        (Linked(P2, EAN), NO_TEXT, NO_MARK, Linked(P2, EAN)),
        (CONFLICT, NO_TEXT, NO_MARK, Unmatched()),  # between the rejected one and another
        (Conflict(P2, P3), NO_TEXT, NO_MARK, Unmatched()),
        (CONFLICT, CONFIRMED, NO_MARK, Unmatched()),  # a conflict is still a match, so the text is not used
        (Unmatched(), CLOSE, NO_MARK, Unmatched()),
        (Unmatched(), CONFIRMED, NO_MARK, Linked(P3, TEXT)),
        (Unmatched(), NO_TEXT, NO_MARK, Unmatched()),
        (Unmatched(), NO_TEXT, BUNDLE, Ignored()),
        (Linked(P2, EAN), NO_TEXT, KIT, Linked(P2, EAN)),
    ],
)
def test_after_different_another_product_can_link_but_nothing_is_asked(
    by_codes: Linked | Conflict | Unmatched, by_text: TextMatch, marks: frozenset[TitleMark], decision: MatchDecision
) -> None:
    verdict = reach_verdict(evidence(by_codes, by_text, marks), remembered(DIFFERENT, ReviewCandidate(P1, TEXT, 66)))

    assert verdict == ListingVerdict(decision)


def test_different_over_a_conflict_rejects_both_products() -> None:
    item = remembered(DIFFERENT, BY_EAN_1, BY_MPN_2)

    assert reach_verdict(evidence(CONFLICT), item) == ListingVerdict(Unmatched())


EARLIER = ReviewCandidate(P1, ANSWER)


@pytest.mark.parametrize(
    ("answer", "by_codes", "by_text", "marks", "verdict"),
    [
        (SAME, Linked(P2, EAN), NO_TEXT, NO_MARK, ListingVerdict(Doubtful(), (EARLIER, ReviewCandidate(P2, EAN)))),
        (SAME, Linked(P1, EAN), NO_TEXT, NO_MARK, ListingVerdict(Linked(P1, EAN))),
        (NEW, Linked(P1, MPN), NO_TEXT, NO_MARK, ListingVerdict(Linked(P1, MPN))),
        (SAME, CONFLICT, NO_TEXT, NO_MARK, ListingVerdict(CONFLICT, (BY_EAN_1, BY_MPN_2))),
        (
            SAME,
            Conflict(P2, P3),
            NO_TEXT,
            NO_MARK,
            ListingVerdict(Conflict(P2, P3), (EARLIER, ReviewCandidate(P2, EAN), ReviewCandidate(P3, MPN))),
        ),
        (SAME, Unmatched(), NO_TEXT, NO_MARK, ListingVerdict(Doubtful(), (EARLIER,))),
        (SAME, Unmatched(), CLOSE, NO_MARK, ListingVerdict(Doubtful(), (EARLIER, *CLOSE_ONES))),
        (SAME, Unmatched(), CONFIRMED, NO_MARK, ListingVerdict(Doubtful(), (EARLIER, *CONFIRMED_ONES))),
        (SAME, Linked(P1, EAN), NO_TEXT, BUNDLE, ListingVerdict(Ignored())),
        (SAME, Unmatched(), NO_TEXT, KIT, ListingVerdict(Ignored())),
        (DIFFERENT, Linked(P2, EAN), NO_TEXT, NO_MARK, ListingVerdict(Doubtful(), (ReviewCandidate(P2, EAN),))),
        (DIFFERENT, Unmatched(), CLOSE, NO_MARK, ListingVerdict(Doubtful(), CLOSE_ONES)),
        (IGNORE, Unmatched(), NO_TEXT, NO_MARK, ListingVerdict(Doubtful(), ())),
        (IGNORE, Linked(P2, EAN), NO_TEXT, NO_MARK, ListingVerdict(Doubtful(), (ReviewCandidate(P2, EAN),))),
        (IGNORE, Unmatched(), NO_TEXT, BUNDLE, ListingVerdict(Ignored())),
    ],
)
def test_changed_codes_ask_again(
    answer: ReviewAnswer,
    by_codes: Linked | Conflict | Unmatched,
    by_text: TextMatch,
    marks: frozenset[TitleMark],
    verdict: ListingVerdict,
) -> None:
    item = remembered(answer, ReviewCandidate(P1, TEXT, 66))

    assert reach_verdict(evidence(by_codes, by_text, marks, CHANGED), item) == verdict


def test_the_earlier_product_is_named_once_when_the_text_finds_it_too() -> None:
    text = TextMatch(None, (TextCandidate(P3, 80), TextCandidate(P1, 75)))

    verdict = reach_verdict(evidence(Unmatched(), text, codes=CHANGED), remembered(SAME))

    assert verdict == ListingVerdict(Doubtful(), (EARLIER, ReviewCandidate(P3, TEXT, 80)))
