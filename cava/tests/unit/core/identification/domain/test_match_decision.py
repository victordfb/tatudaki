import pytest

from cava.core.identification.domain.match_decision import (
    Conflict,
    Linked,
    MatchBasis,
    MatchDecision,
    Unmatched,
    decide_match,
)
from cava.core.identification.domain.product import ProductId

P1, P2 = ProductId.new(), ProductId.new()


@pytest.mark.parametrize(
    ("gtin_owner", "mpn_owner", "decision"),
    [
        (None, None, Unmatched()),
        (P1, None, Linked(P1, MatchBasis.EAN)),
        (None, P1, Linked(P1, MatchBasis.MPN)),
        (P1, P1, Linked(P1, MatchBasis.EAN)),
        (P1, P2, Conflict(gtin_product=P1, mpn_product=P2)),
        (P2, P1, Conflict(gtin_product=P2, mpn_product=P1)),
    ],
)
def test_the_owners_of_the_codes_decide(
    gtin_owner: ProductId | None, mpn_owner: ProductId | None, decision: MatchDecision
) -> None:
    assert decide_match(gtin_owner, mpn_owner) == decision


def test_the_bases_have_the_names_of_the_issue() -> None:
    assert [basis.value for basis in MatchBasis] == ["EAN", "MPN", "TEXT", "ANSWER"]


def test_one_product_is_no_conflict() -> None:
    with pytest.raises(ValueError, match="no conflict"):
        Conflict(P1, P1)
