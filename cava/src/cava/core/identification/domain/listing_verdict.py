import dataclasses
from dataclasses import dataclass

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

type Candidates = tuple[ReviewCandidate, ...]


@dataclass(frozen=True, slots=True)
class ListingEvidence:
    codes: JudgedCodes
    marks: frozenset[TitleMark]
    by_codes: Linked | Conflict | Unmatched
    by_text: TextMatch  # without the rejected products, and for a bundle or kit only over products called one too
    bundles: frozenset[ProductId] = frozenset()  # the products of `by_codes` that are bundles themselves


@dataclass(frozen=True, slots=True)
class ListingVerdict:
    decision: MatchDecision
    question: Candidates | None = None  # None: nothing to ask; empty: ask, but no product is close


@dataclass(frozen=True, slots=True)
class _Finding:
    """What the evidence says before any answer is considered."""

    decision: MatchDecision
    candidates: Candidates = ()


def reach_verdict(evidence: ListingEvidence, remembered: ReviewItem | None) -> ListingVerdict:
    """`remembered` is the listing's latest answered item; its answer wins while the codes stay the same (BR-IDN-8)."""
    if remembered is None or remembered.answer is None:
        return _verdict_of(_find(evidence))
    answer = remembered.answer_for(evidence.codes)
    if answer is None:
        return _ask_again(_find(evidence), remembered.answer)
    return _apply(answer, evidence, remembered.rejected_for(evidence.codes))


def _verdict_of(finding: _Finding) -> ListingVerdict:
    asks = isinstance(finding.decision, Conflict | Doubtful)
    return ListingVerdict(finding.decision, finding.candidates if asks else None)


def _apply(answer: ReviewAnswer, evidence: ListingEvidence, rejected: frozenset[ProductId]) -> ListingVerdict:
    if answer.product_id is not None:
        return ListingVerdict(Linked(answer.product_id, MatchBasis.ANSWER))
    if answer.kind is AnswerKind.IGNORE:
        return ListingVerdict(Ignored())
    by_codes = _without(rejected, evidence.by_codes)
    finding = _find(dataclasses.replace(evidence, by_codes=by_codes))
    asks = isinstance(finding.decision, Conflict | Doubtful)
    return ListingVerdict(Unmatched() if asks else finding.decision)


def _ask_again(finding: _Finding, earlier: ReviewAnswer) -> ListingVerdict:
    """The codes changed after the answer, so it no longer decides, and neither do the new codes alone."""
    match finding.decision:
        case Ignored():
            return ListingVerdict(finding.decision)
        case Linked(product_id, MatchBasis.EAN | MatchBasis.MPN) if product_id == earlier.product_id:
            return ListingVerdict(finding.decision)
        case Conflict():
            return ListingVerdict(finding.decision, _with_earlier(earlier.product_id, finding.candidates))
        case _:
            return ListingVerdict(Doubtful(), _with_earlier(earlier.product_id, finding.candidates))


def _find(evidence: ListingEvidence) -> _Finding:
    """Codes first, and text only when they match nothing (BR-IDN-4)."""
    match _allowed_by_marks(evidence):
        case Linked(product_id, basis) as linked:
            return _Finding(linked, (ReviewCandidate(product_id, basis),))
        case Conflict(gtin_product, mpn_product) as conflict:
            by_ean, by_mpn = (
                ReviewCandidate(gtin_product, MatchBasis.EAN),
                ReviewCandidate(mpn_product, MatchBasis.MPN),
            )
            return _Finding(conflict, (by_ean, by_mpn))
    text = evidence.by_text
    if text.linked is not None:
        others = (candidate for candidate in text.candidates if candidate != text.linked)
        return _Finding(
            Linked(text.linked.product_id, MatchBasis.TEXT),
            (_by_text(text.linked), *(_by_text(candidate) for candidate in others)),
        )
    if text.candidates:
        return _Finding(Doubtful(), tuple(_by_text(candidate) for candidate in text.candidates))
    return _Finding(Ignored() if evidence.marks else Unmatched())


def _allowed_by_marks(evidence: ListingEvidence) -> Linked | Conflict | Unmatched:
    """Codes link a kit, which has its own EAN, but a bundle often shows the EAN of one of its parts (BR-IDN-7)."""
    if TitleMark.BUNDLE not in evidence.marks or not evidence.bundles.isdisjoint(products_named_by(evidence.by_codes)):
        return evidence.by_codes
    return Unmatched()


def _without(rejected: frozenset[ProductId], decision: Linked | Conflict | Unmatched) -> Linked | Conflict | Unmatched:
    """A conflict with only one rejected product stays: the other one is not trusted by itself."""
    return Unmatched() if rejected.issuperset(products_named_by(decision)) else decision


def products_named_by(decision: Linked | Conflict | Unmatched) -> tuple[ProductId, ...]:
    match decision:
        case Linked(product_id):
            return (product_id,)
        case Conflict(gtin_product, mpn_product):
            return (gtin_product, mpn_product)
        case Unmatched():
            return ()


def _by_text(candidate: TextCandidate) -> ReviewCandidate:
    return ReviewCandidate(candidate.product_id, MatchBasis.TEXT, candidate.similarity)


def _with_earlier(earlier: ProductId | None, candidates: Candidates) -> Candidates:
    """The product of the earlier answer comes first, unless a code names it already, which says more."""
    if earlier is None:
        return candidates
    if any(found.product_id == earlier and found.reason is not MatchBasis.TEXT for found in candidates):
        return candidates
    others = (found for found in candidates if found.product_id != earlier)
    return (ReviewCandidate(earlier, MatchBasis.ANSWER), *others)
