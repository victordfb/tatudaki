from typing import Protocol

from cava.core.identification.domain.match_decision import MatchDecision
from cava.core.identification.domain.product_identifiers import ProductIdentifiers


class ProductMatcher(Protocol):
    def match(self, identifiers: ProductIdentifiers) -> MatchDecision:
        """Raises ValueError when several GTINs belong to different products; a listing has at most one."""
        ...
