from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from cava.core.identification.application.queries.list_review_items import ReviewCandidateView, ReviewItemView
from cava.desktop.formatting import format_instant
from cava.desktop.messages import (
    ANSWER_CONFIRMATION,
    ANSWER_DIFFERENT,
    ANSWER_IGNORE,
    ANSWER_NEW,
    ANSWER_SAME,
    CODE_BRAND,
    CODE_GTIN,
    CODE_MODEL,
    CODE_MPN,
    DONE_DIFFERENT,
    DONE_IGNORE,
    DONE_NEW,
    DONE_SAME,
    NO_CODES,
    REASON_ANSWER,
    REASON_EAN,
    REASON_MPN,
    REASON_TEXT,
    REASON_TEXT_PERCENT,
)

type AnswerKind = Literal["same", "different", "new", "ignore"]


@dataclass(frozen=True, slots=True)
class AnswerOption:
    kind: AnswerKind
    label: str
    product_id: UUID | None
    confirmation: str
    done_text: str


@dataclass(frozen=True, slots=True)
class CandidateLine:
    product_id: UUID
    name: str
    text: str


@dataclass(frozen=True, slots=True)
class ReviewRowModel:
    item_id: UUID
    title: str
    source_name: str
    opened_text: str
    codes_text: str
    url: str
    candidates: tuple[CandidateLine, ...]
    options: tuple[AnswerOption, ...]

    @property
    def summary(self) -> str:
        return f"{self.title} — {self.source_name}"


def build_review_rows(items: tuple[ReviewItemView, ...], source_names: Mapping[str, str]) -> tuple[ReviewRowModel, ...]:
    return tuple(_row(item, source_names) for item in items)


def _row(item: ReviewItemView, source_names: Mapping[str, str]) -> ReviewRowModel:
    return ReviewRowModel(
        item_id=item.item_id,
        title=item.title,
        source_name=source_names.get(item.source, item.source),
        opened_text=format_instant(item.opened_at),
        codes_text=_codes(item),
        url=item.url,
        candidates=tuple(CandidateLine(c.product_id, c.name, _candidate_text(c)) for c in item.candidates),
        options=_options(item),
    )


def _codes(item: ReviewItemView) -> str:
    parts = (
        (CODE_GTIN, item.gtin),
        (CODE_BRAND, item.brand),
        (CODE_MODEL, item.model),
        (CODE_MPN, item.mpn),
    )
    text = "; ".join(f"{label} {value}" for label, value in parts if value)
    return text or NO_CODES


def _candidate_text(candidate: ReviewCandidateView) -> str:
    match candidate.reason:
        case "EAN":
            reason = REASON_EAN
        case "MPN":
            reason = REASON_MPN
        case "TEXT":
            reason = (
                REASON_TEXT
                if candidate.similarity is None
                else REASON_TEXT_PERCENT.format(percent=candidate.similarity)
            )
        case "ANSWER":
            reason = REASON_ANSWER
    return f"{candidate.name} — {reason}"


def _options(item: ReviewItemView) -> tuple[AnswerOption, ...]:
    same = tuple(
        _option(
            "same", ANSWER_SAME.format(name=c.name), c.product_id, DONE_SAME.format(title=item.title, product=c.name)
        )
        for c in item.candidates
    )
    different = (
        (_option("different", ANSWER_DIFFERENT, None, DONE_DIFFERENT.format(title=item.title)),)
        if item.candidates
        else ()
    )
    return (
        *same,
        *different,
        _option("new", ANSWER_NEW, None, DONE_NEW.format(title=item.title)),
        _option("ignore", ANSWER_IGNORE, None, DONE_IGNORE.format(title=item.title)),
    )


def _option(kind: AnswerKind, label: str, product_id: UUID | None, done_text: str) -> AnswerOption:
    return AnswerOption(kind, label, product_id, ANSWER_CONFIRMATION.format(label=label), done_text)
