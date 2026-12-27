from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProductQuery:
    """What is typed in a source's search box; a GTIN is a valid text."""

    text: str

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise ValueError("a product query cannot be blank")
