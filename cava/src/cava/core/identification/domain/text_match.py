from collections.abc import Iterable
from dataclasses import dataclass

from cava.core.identification.domain.product import Product, ProductId
from cava.core.identification.domain.product_identifiers import Gtin
from cava.core.identification.domain.product_text import ProductText, TitleMark, marks_of
from cava.core.identification.domain.review_item import JudgedCodes

_FEWEST_SHARED_WORDS = 2


@dataclass(frozen=True, slots=True)
class TextMatchPolicy:
    auto_confirm_above: int = 90  # a similarity, in percent
    candidate_from: int = 75  # the shared words, in percent of the shorter text
    max_candidates: int = 5

    def __post_init__(self) -> None:
        for percent in (self.auto_confirm_above, self.candidate_from):
            if not 0 <= percent <= 100:
                raise ValueError(f"a text match limit is a percentage from 0 to 100, got {percent}")
        if self.max_candidates < 1:
            raise ValueError(f"at least 1 candidate must be kept, got {self.max_candidates}")


@dataclass(frozen=True, slots=True)
class ListingText:
    text: ProductText
    marks: frozenset[TitleMark]
    codes: JudgedCodes

    @classmethod
    def of(cls, title: str, brand: str | None, model: str | None, codes: JudgedCodes) -> ListingText:
        return cls(ProductText.of(title, brand, model), marks_of(title), codes)


@dataclass(frozen=True, slots=True)
class KnownProduct:
    """A product with its text already split, to compare it with many listings."""

    product_id: ProductId
    text: ProductText
    brand_and_model: frozenset[str] | None  # None: one of them is missing, so text never links to it
    marks: frozenset[TitleMark]
    gtins: frozenset[Gtin]
    mpn_key: str | None

    @classmethod
    def of(cls, product: Product) -> KnownProduct:
        mpn, model = product.identifiers.mpn, product.identifiers.model
        branded = mpn or model  # they share one brand
        brand_text = None if branded is None else branded.brand.text
        model_text = None if model is None else model.model.text
        brand_words, model_words = ProductText.of(brand_text).words, ProductText.of(model_text).words
        return cls(
            product_id=product.product_id,
            text=ProductText.of(product.name, brand_text, model_text),
            brand_and_model=brand_words | model_words if brand_words and model_words else None,
            marks=marks_of(product.name),
            gtins=product.identifiers.gtins,
            mpn_key=None if mpn is None else mpn.mpn.key,
        )


@dataclass(frozen=True, slots=True)
class TextCandidate:
    product_id: ProductId
    similarity: int  # percent


@dataclass(frozen=True, slots=True)
class TextMatch:
    linked: TextCandidate | None = None  # the only product whose text is enough by itself
    candidates: tuple[TextCandidate, ...] = ()  # the most similar first, always with the linked one


def match_by_text(listing: ListingText, products: Iterable[KnownProduct], policy: TextMatchPolicy) -> TextMatch:
    """A bundle or kit is compared only with the products that are called one too (BR-IDN-7).

    The other way round, a listing without a mark can be asked about over such a product, but never links to it.
    """
    confirmed: list[TextCandidate] = []
    close: list[TextCandidate] = []
    for product in products:
        if not listing.marks <= product.marks:
            continue
        candidate = TextCandidate(product.product_id, similarity_of(listing.text, product.text))
        if candidate.similarity > policy.auto_confirm_above and _is_the_same_item(listing, product):
            confirmed.append(candidate)
        elif _is_close(listing.text, product.text, policy):
            close.append(candidate)
    best_first = sorted(confirmed + close, key=lambda found: (-found.similarity, found.product_id.value))
    linked = confirmed[0] if len(confirmed) == 1 else None
    kept = best_first[: policy.max_candidates]
    if linked is not None and linked not in kept:
        kept[-1] = linked
    return TextMatch(linked, tuple(kept))


def similarity_of(one: ProductText, other: ProductText) -> int:
    """The share of words in common, in percent, rounded down."""
    total = len(one.words) + len(other.words)
    return 200 * len(one.words & other.words) // total if total else 0


def _is_close(one: ProductText, other: ProductText, policy: TextMatchPolicy) -> bool:
    shared, shorter = len(one.words & other.words), min(len(one.words), len(other.words))
    return shared >= _FEWEST_SHARED_WORDS and 100 * shared >= policy.candidate_from * shorter


def _is_the_same_item(listing: ListingText, product: KnownProduct) -> bool:
    return (
        listing.marks == product.marks  # a joining "+" is no word, so the variant words do not show it
        and listing.text.number_words == product.text.number_words
        and listing.text.variant_words == product.text.variant_words
        and product.brand_and_model is not None
        and product.brand_and_model <= listing.text.words
        and not _codes_contradict(listing.codes, product)
    )


def _codes_contradict(codes: JudgedCodes, product: KnownProduct) -> bool:
    other_gtin = codes.gtin is not None and bool(product.gtins) and codes.gtin not in product.gtins
    other_mpn = codes.mpn_key is not None and product.mpn_key is not None and codes.mpn_key != product.mpn_key
    return other_gtin or other_mpn
