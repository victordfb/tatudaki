from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from cava.core.planning.domain.offer import Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.shopping_list import Line
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, Quantity
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class LinesWithoutOffers:
    line_labels: tuple[str, ...]

    @property
    def message(self) -> str:
        return "no offers for: " + ", ".join(self.line_labels)


@dataclass(frozen=True, slots=True)
class MissingShippingRules:
    order_groups: tuple[OrderGroup, ...]

    @property
    def message(self) -> str:
        return "no shipping fee for: " + ", ".join(group.display_name for group in self.order_groups)


type PlanProblemRejected = LinesWithoutOffers | MissingShippingRules


@dataclass(frozen=True, slots=True)
class PlanProblem:
    """The lines to cover, the offers that can cover them (valid pairs, §8) and the shipping of their groups.

    Offers carry their resolved prices: source PIX rules are already applied (BR-DSC-10).
    """

    lines: tuple[Line, ...]
    offers: tuple[Offer, ...]
    shipping_rules: tuple[ShippingRule, ...]

    @classmethod
    def build(
        cls,
        lines: Sequence[Line],
        offers: Iterable[Offer],
        shipping_rules: Iterable[ShippingRule],
        pix_rules: Iterable[PixDiscountRule] = (),
    ) -> Result[PlanProblem, PlanProblemRejected]:
        rules_by_source: dict[str, PixDiscountRule] = {}
        for pix_rule in pix_rules:
            if pix_rule.source in rules_by_source:
                raise ValueError(f"two PIX rules for {pix_rule.source}")
            rules_by_source[pix_rule.source] = pix_rule
        all_offers = tuple(
            offer.with_pix_rule(rules_by_source[offer.order_group.source])
            if offer.order_group.source in rules_by_source
            else offer
            for offer in offers
        )
        candidates_by_line = {line.line_number: _candidates(line, all_offers) for line in lines}
        lines_without_offers = tuple(line.label for line in lines if not candidates_by_line[line.line_number])
        if lines_without_offers:
            return Err(LinesWithoutOffers(lines_without_offers))

        candidate_ids = {offer.offer_id for candidates in candidates_by_line.values() for offer in candidates}
        candidate_offers = tuple(offer for offer in all_offers if offer.offer_id in candidate_ids)
        rules_by_group = {rule.order_group: rule for rule in shipping_rules}
        groups_without_rules = sorted(
            {offer.order_group for offer in candidate_offers if offer.order_group not in rules_by_group},
            key=lambda group: group.sort_key,
        )
        if groups_without_rules:
            return Err(MissingShippingRules(tuple(groups_without_rules)))

        used_groups = {offer.order_group for offer in candidate_offers}
        return Ok(
            cls(
                lines=tuple(lines),
                offers=candidate_offers,
                shipping_rules=tuple(rule for group, rule in rules_by_group.items() if group in used_groups),
            )
        )

    def candidate_offers_for(self, line: Line) -> tuple[Offer, ...]:
        return _candidates(line, self.offers)

    def order_groups(self) -> tuple[OrderGroup, ...]:
        return tuple(sorted({offer.order_group for offer in self.offers}, key=lambda group: group.sort_key))

    def shipping_fee_for(self, order_group: OrderGroup) -> Money:
        for rule in self.shipping_rules:
            if rule.order_group == order_group:
                return rule.fee
        raise KeyError(order_group)

    def offer(self, offer_id: OfferId) -> Offer:
        for candidate in self.offers:
            if candidate.offer_id == offer_id:
                return candidate
        raise KeyError(offer_id)


def _candidates(line: Line, offers: Iterable[Offer]) -> tuple[Offer, ...]:
    return tuple(
        sorted(
            (offer for offer in offers if line.accepts(offer) and offer.available_units != 0),
            key=lambda offer: offer.offer_id,
        )
    )


@dataclass(frozen=True, slots=True)
class Allocation:
    line_number: int
    offer_id: OfferId
    payment_method: PaymentMethod
    units: Quantity


@dataclass(frozen=True, slots=True)
class PlanSolution:
    allocations: tuple[Allocation, ...]
    proven_optimal: bool
