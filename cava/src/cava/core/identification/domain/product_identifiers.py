import re
from dataclasses import dataclass, field

_GTIN_LENGTHS = frozenset({8, 12, 13, 14})
_GTIN_14 = re.compile(r"[0-9]{14}")
_GTIN_SEPARATORS = re.compile(r"[\s\-\u2010\u2011]")  # white space and hyphens
_CODE_SEPARATORS = re.compile(r"[\s\-\u2010-\u2015\u2212\uFE58\uFE63\uFF0D_./]")  # white space, every dash, _ . /


@dataclass(frozen=True, slots=True, order=True)
class Gtin:
    """A trade item number (EAN, UPC) padded to 14 digits, so every way of writing one compares equal (BR-IDN-2)."""

    value: str

    def __post_init__(self) -> None:
        if _GTIN_14.fullmatch(self.value) is None:
            raise ValueError(f'a GTIN needs 14 digits, got "{self.value}"')
        if int(self.value) == 0:
            raise ValueError("a GTIN cannot be all zeros")
        if not _has_valid_check_digit(self.value):
            raise ValueError(f"GTIN {self.value} has a wrong check digit")

    @classmethod
    def parse(cls, text: str) -> Gtin | None:
        digits = _GTIN_SEPARATORS.sub("", text)
        if len(digits) not in _GTIN_LENGTHS:
            return None
        try:
            return cls(digits.zfill(14))
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class CodeText:
    """A brand, MPN or model as given, compared without its letter case and separators (BR-IDN-3)."""

    text: str = field(compare=False)
    key: str = field(init=False, repr=False)

    def __post_init__(self) -> None:
        key = _CODE_SEPARATORS.sub("", self.text.upper())
        if not key:
            raise ValueError(f'"{self.text}" has nothing to compare')
        object.__setattr__(self, "key", key)

    @classmethod
    def parse(cls, text: str | None) -> CodeText | None:
        if text is None:
            return None
        try:
            return cls(text)
        except ValueError:
            return None


@dataclass(frozen=True, slots=True)
class BrandedMpn:
    """A manufacturer part number, unique only within its brand."""

    brand: CodeText
    mpn: CodeText

    @classmethod
    def parse(cls, brand: str | None, mpn: str | None) -> BrandedMpn | None:
        brand_text, mpn_text = CodeText.parse(brand), CodeText.parse(mpn)
        return None if brand_text is None or mpn_text is None else cls(brand_text, mpn_text)


@dataclass(frozen=True, slots=True)
class BrandModel:
    brand: CodeText
    model: CodeText

    @classmethod
    def parse(cls, brand: str | None, model: str | None) -> BrandModel | None:
        brand_text, model_text = CodeText.parse(brand), CodeText.parse(model)
        return None if brand_text is None or model_text is None else cls(brand_text, model_text)


@dataclass(frozen=True, slots=True)
class ProductIdentifiers:
    """The usable codes of a product, a listing or a shopping-list line; brand and model identify nothing alone."""

    gtins: frozenset[Gtin] = frozenset()
    mpn: BrandedMpn | None = None
    model: BrandModel | None = None

    def __post_init__(self) -> None:
        if self.mpn is not None and self.model is not None and self.mpn.brand != self.model.brand:
            raise ValueError(
                f'the MPN and the model need the same brand, got "{self.mpn.brand.text}" and "{self.model.brand.text}"'
            )

    @property
    def has_code(self) -> bool:
        """Whether a GTIN or a brand and MPN can identify it."""
        return bool(self.gtins) or self.mpn is not None

    @classmethod
    def from_texts(
        cls,
        gtins: tuple[str, ...] = (),
        brand: str | None = None,
        model: str | None = None,
        mpn: str | None = None,
    ) -> ProductIdentifiers:
        """Leaves out every code that cannot be used; the others still count."""
        parsed_gtins = (Gtin.parse(text) for text in gtins)
        return cls(
            gtins=frozenset(gtin for gtin in parsed_gtins if gtin is not None),
            mpn=BrandedMpn.parse(brand, mpn),
            model=BrandModel.parse(brand, model),
        )


def _has_valid_check_digit(gtin_14: str) -> bool:
    # GS1: from the left of 14 digits the weights are 3, 1, 3, 1...; with the check digit the sum is a multiple of 10.
    return sum(int(digit) * (3 if index % 2 == 0 else 1) for index, digit in enumerate(gtin_14)) % 10 == 0
