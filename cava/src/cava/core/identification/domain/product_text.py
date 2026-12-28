import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum

_WORD_CHARACTER = r"[^\W_]"
_DECIMAL_COMMA = re.compile(r"(?<=\d),(?=\d)")
_NUMBER_AND_UNIT = re.compile(
    rf"(?<!{_WORD_CHARACTER})(?<!\d\.)((?:\d+X)?\d+(?:\.\d+)?)\s+(TB|GB|MB|GHZ|MHZ|W|MM)(?!{_WORD_CHARACTER})"
)
# A final "+" belongs to its word: SN850X+ is not SN850X.
_WORD = re.compile(rf"(?:{_WORD_CHARACTER}|(?<=\d)\.(?=\d))+(?:\+(?!{_WORD_CHARACTER}))?")
_LINKING_WORDS = frozenset({"A", "O", "AS", "OS", "E", "DE", "DA", "DO", "DAS", "DOS", "COM", "PARA", "EM"})
_VARIANT_WORDS = frozenset(
    {
        "TI",
        "SUPER",
        "XT",
        "XTX",
        "X",
        "S",
        "SE",
        "PRO",
        "MAX",
        "PLUS",
        "ULTRA",
        "MINI",
        "LITE",
        "KIT",
        "KITS",
        "COMBO",
        "BUNDLE",
    }
)

_JOINING_PLUS = re.compile(r"(?<=\s)\+(?=\s)")
_ENDS_WITH_80 = re.compile(r"\b80\s+$")  # "80 + Gold" is a power supply's efficiency


class TitleMark(StrEnum):
    BUNDLE = "bundle"
    KIT = "kit"


@dataclass(frozen=True, slots=True)
class ProductText:
    """The words that say what an item is, without their order, letter case and accents (BR-IDN-4)."""

    words: frozenset[str]
    number_words: frozenset[str] = field(init=False, repr=False, compare=False)
    variant_words: frozenset[str] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        numbers = (word for word in self.words if any(character.isdigit() for character in word))
        variants = (word for word in self.words if word.removesuffix("+") in _VARIANT_WORDS)
        object.__setattr__(self, "number_words", frozenset(numbers))
        object.__setattr__(self, "variant_words", frozenset(variants))

    @classmethod
    def of(cls, *texts: str | None) -> ProductText:
        return cls(frozenset(word for text in texts if text is not None for word in _words_of(text)))


def marks_of(title: str) -> frozenset[TitleMark]:
    """What says that the title is of several items sold together (BR-IDN-7)."""
    words = frozenset(_words_of(title))
    marks: set[TitleMark] = set()
    if not words.isdisjoint({"COMBO", "BUNDLE"}) or _joins_items(title):
        marks.add(TitleMark.BUNDLE)
    if not words.isdisjoint({"KIT", "KITS"}):
        marks.add(TitleMark.KIT)
    return frozenset(marks)


def _words_of(text: str) -> Iterable[str]:
    # NFD and not NFKD, which would turn "Ryzen™" into "RyzenTM".
    decomposed = unicodedata.normalize("NFD", text.upper())
    plain = "".join(character for character in decomposed if not unicodedata.combining(character))
    joined = _NUMBER_AND_UNIT.sub(r"\1\2", _DECIMAL_COMMA.sub(".", plain))
    return (word for word in _WORD.findall(joined) if word not in _LINKING_WORDS)


def _joins_items(title: str) -> bool:
    return any(_ENDS_WITH_80.search(title[: plus.start()]) is None for plus in _JOINING_PLUS.finditer(title))
