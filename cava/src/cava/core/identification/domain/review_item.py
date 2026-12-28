import dataclasses
import uuid
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from cava.core.identification.domain.match_decision import MatchBasis
from cava.core.identification.domain.product import ProductId
from cava.core.identification.domain.product_identifiers import CodeText, Gtin
from cava.core.shared_kernel.clock import in_business_time_zone


@dataclass(frozen=True, slots=True)
class ReviewItemId:
    value: uuid.UUID

    @classmethod
    def new(cls) -> ReviewItemId:
        return cls(uuid.uuid7())


@dataclass(frozen=True, slots=True)
class JudgedCodes:
    """A listing's codes as compared, to notice when they change; None: not shown, or not usable."""

    gtin: Gtin | None = None
    mpn_key: str | None = None  # without the brand, whose change alone is no change of codes

    @classmethod
    def from_texts(cls, gtin: str | None, mpn: str | None) -> JudgedCodes:
        mpn_text = CodeText.parse(mpn)
        return cls(None if gtin is None else Gtin.parse(gtin), None if mpn_text is None else mpn_text.key)

    def changed_from(self, earlier: JudgedCodes) -> bool:
        """A code that appeared or is another; one that disappeared says nothing new."""
        return (self.gtin is not None and self.gtin != earlier.gtin) or (
            self.mpn_key is not None and self.mpn_key != earlier.mpn_key
        )

    def or_else(self, earlier: JudgedCodes) -> JudgedCodes:
        """These codes, and the earlier ones where there is none now."""
        return JudgedCodes(self.gtin or earlier.gtin, self.mpn_key or earlier.mpn_key)


@dataclass(frozen=True, slots=True)
class ReviewCandidate:
    product_id: ProductId
    reason: MatchBasis
    similarity: int | None = None  # a percentage, only by text

    def __post_init__(self) -> None:
        if (self.similarity is not None) != (self.reason is MatchBasis.TEXT):
            raise ValueError(f"a candidate has a similarity only by text, got {self.similarity} by {self.reason}")


class ReviewStatus(StrEnum):
    OPEN = "open"
    ANSWERED = "answered"
    WITHDRAWN = "withdrawn"


class AnswerKind(StrEnum):
    SAME = "same"
    DIFFERENT = "different"
    NEW = "new"
    IGNORE = "ignore"


@dataclass(frozen=True, slots=True)
class ReviewAnswer:
    kind: AnswerKind
    product_id: ProductId | None = None  # the confirmed or the created product

    def __post_init__(self) -> None:
        if (self.product_id is not None) != (self.kind in (AnswerKind.SAME, AnswerKind.NEW)):
            raise ValueError(f'the answer "{self.kind}" {"needs a" if self.product_id is None else "has no"} product')


@dataclass(frozen=True, slots=True)
class ReviewItem:
    """A question to a person about one listing. Once answered, it is what Cava remembers (BR-IDN-8)."""

    item_id: ReviewItemId
    listing_id: uuid.UUID
    codes: JudgedCodes
    candidates: tuple[ReviewCandidate, ...]
    opened_at: datetime
    status: ReviewStatus = ReviewStatus.OPEN
    closed_at: datetime | None = None
    answer: ReviewAnswer | None = None

    def __post_init__(self) -> None:
        if len({candidate.product_id for candidate in self.candidates}) != len(self.candidates):
            raise ValueError(f"review item {self.item_id.value} has the same candidate twice")
        if (self.closed_at is None) != self.is_open:
            raise ValueError(f"review item {self.item_id.value} needs a closing time only when it is closed")
        if (self.answer is not None) != (self.status is ReviewStatus.ANSWERED):
            raise ValueError(f"review item {self.item_id.value} needs an answer only when it is answered")
        object.__setattr__(self, "opened_at", in_business_time_zone(self.opened_at))
        if self.closed_at is not None:
            object.__setattr__(self, "closed_at", in_business_time_zone(self.closed_at))

    @classmethod
    def opened(
        cls, listing_id: uuid.UUID, codes: JudgedCodes, candidates: tuple[ReviewCandidate, ...], at: datetime
    ) -> ReviewItem:
        return cls(ReviewItemId.new(), listing_id, codes, candidates, at)

    @property
    def is_open(self) -> bool:
        return self.status is ReviewStatus.OPEN

    def updated(self, codes: JudgedCodes, candidates: tuple[ReviewCandidate, ...]) -> ReviewItem:
        self._require_open()
        return dataclasses.replace(self, codes=codes, candidates=candidates)

    def answered(self, answer: ReviewAnswer, at: datetime) -> ReviewItem:
        self._require_open()
        return dataclasses.replace(self, status=ReviewStatus.ANSWERED, answer=answer, closed_at=at)

    def withdrawn(self, at: datetime) -> ReviewItem:
        """The question disappeared before anyone answered it."""
        self._require_open()
        return dataclasses.replace(self, status=ReviewStatus.WITHDRAWN, closed_at=at)

    def answer_for(self, codes: JudgedCodes) -> ReviewAnswer | None:
        """The answer while it counts: it was given for the codes that the person saw."""
        return None if codes.changed_from(self.codes) else self.answer

    def rejected_for(self, codes: JudgedCodes) -> frozenset[ProductId]:
        """The products that the listing is known not to be."""
        answer = self.answer_for(codes)
        if answer is None or answer.kind is not AnswerKind.DIFFERENT:
            return frozenset()
        return frozenset(candidate.product_id for candidate in self.candidates)

    def _require_open(self) -> None:
        if not self.is_open:
            raise ValueError(f"review item {self.item_id.value} is closed ({self.status})")
