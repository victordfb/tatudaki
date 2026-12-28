from collections import defaultdict
from collections.abc import Iterable, Sequence, Set
from dataclasses import dataclass, replace
from datetime import date, datetime
from enum import StrEnum

from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import Coupon, CouponCode, CouponPriceBase, CouponPriceBaseRule
from cava.core.planning.domain.offer import STALE_AFTER, Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.shopping_list import Line, LineRejection, UsefulExtra
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result


class UnfulfillableReason(StrEnum):
    """Why a line cannot be bought; the first one that applies is used, in this order."""

    IDENTIFIER_CONFLICT = "identifier_conflict"
    NO_USABLE_IDENTIFIER = "no_usable_identifier"
    AMBIGUOUS_MODEL = "ambiguous_model"
    ONLY_STALE_OFFERS = "only_stale_offers"
    ONLY_UNDATED_OFFERS = "only_undated_offers"
    NO_OFFERS = "no_offers"
    INSUFFICIENT_STOCK = "insufficient_stock"
    NO_VALID_COMBINATION = "no_valid_combination"


@dataclass(frozen=True, slots=True)
class UnfulfillableLine:
    """A requested line the plan leaves out: a line is bought in full or not at all (BR-BP-23)."""

    line_number: int
    label: str
    quantity: Quantity
    reason: UnfulfillableReason
    refs: tuple[str, ...]
    available_units: int | None = None  # set only for INSUFFICIENT_STOCK

    def __post_init__(self) -> None:
        if (self.available_units is not None) != (self.reason is UnfulfillableReason.INSUFFICIENT_STOCK):
            raise ValueError(
                f"unfulfillable line {self.line_number}: available units belong to insufficient stock only, "
                f"got {self.available_units} for {self.reason}"
            )

    @classmethod
    def of(cls, line: Line, reason: UnfulfillableReason, available_units: int | None = None) -> UnfulfillableLine:
        return cls(line.line_number, line.label, line.quantity, reason, line.refs, available_units)

    @property
    def description(self) -> str:
        match self.reason:
            case UnfulfillableReason.IDENTIFIER_CONFLICT:
                return "identifier conflict"
            case UnfulfillableReason.NO_USABLE_IDENTIFIER:
                return "no usable identifier"
            case UnfulfillableReason.AMBIGUOUS_MODEL:
                return "ambiguous brand and model"
            case UnfulfillableReason.ONLY_STALE_OFFERS:
                return "only stale offers"
            case UnfulfillableReason.ONLY_UNDATED_OFFERS:
                return "only offers without an arrival date"
            case UnfulfillableReason.NO_OFFERS:
                return "no offers"
            case UnfulfillableReason.INSUFFICIENT_STOCK:
                return f"insufficient stock ({self.available_units} of {self.quantity.units})"
            case UnfulfillableReason.NO_VALID_COMBINATION:
                return "no valid combination of offers"


@dataclass(frozen=True, slots=True)
class MissingShippingRules:
    order_groups: tuple[OrderGroup, ...]

    @property
    def message(self) -> str:
        return "no shipping fee for: " + ", ".join(group.display_name for group in self.order_groups)


@dataclass(frozen=True, slots=True)
class PlanProblem:
    """The lines that can be bought, the offers that can cover them (valid pairs, §8), the shipping of their groups
    and the coupons usable on them.

    Offers carry their resolved prices: source PIX rules are already applied (BR-DSC-10). Coupons are the usable ones
    only: not failed, not expired at the planning instant and with an eligible candidate offer in their group; verified
    and unverified ones are both kept. Shipping rules carry their free-shipping thresholds. Cashback rules are the
    usable ones only: provider enabled, not expired at the planning instant and at a source with a candidate offer.

    Offers also include the ones of useful extras, limited to groups where a line can be bought: an extra never pays
    off alone, so it never rejects a plan. A product accepted by any line follows that line's rules only (BR-BP-19).

    Stale offers, older than 24 h or from a Failing source, are left out unless the request includes them (BR-BP-4).

    With a deadline, offers without an expected arrival are left out, because their lateness cannot be stated. Late
    offers stay candidates for the lines, for when buying on time is impossible, but never for useful extras
    (BR-BP-20, BR-BP-21).

    Lines whose own offers cannot serve them are set apart as unfulfillable and influence nothing else, except that
    their products are never bought as useful extras (BR-BP-23). Rejected lines are set apart too, and have no known
    product to keep out of the extras. There may be no line left.
    """

    lines: tuple[Line, ...]
    offers: tuple[Offer, ...]
    shipping_rules: tuple[ShippingRule, ...]
    coupons: tuple[Coupon, ...] = ()
    coupon_price_bases: tuple[CouponPriceBaseRule, ...] = ()
    cashback_rules: tuple[CashbackRule, ...] = ()
    useful_extras: tuple[UsefulExtra, ...] = ()
    stale_offer_ids: frozenset[OfferId] = frozenset()  # the stale offers kept because the request includes them
    deadline: date | None = None
    unfulfillable_lines: tuple[UnfulfillableLine, ...] = ()
    requested_products: frozenset[ProductId] = frozenset()  # of every requested line, unfulfillable ones included

    @classmethod
    def build(
        cls,
        lines: Sequence[Line],
        offers: Iterable[Offer],
        shipping_rules: Iterable[ShippingRule],
        pix_rules: Iterable[PixDiscountRule] = (),
        *,
        planned_at: datetime,
        coupons: Iterable[Coupon] = (),
        coupon_price_bases: Iterable[CouponPriceBaseRule] = (),
        cashback_rules: Iterable[CashbackRule] = (),
        useful_extras: Iterable[UsefulExtra] = (),
        failing_sources: frozenset[str] = frozenset(),
        include_stale: bool = False,
        deadline: date | None = None,
    ) -> Result[PlanProblem, MissingShippingRules]:
        if planned_at.tzinfo is None or planned_at.utcoffset() is None:
            raise ValueError(f"the planning instant is a naive datetime {planned_at.isoformat()}")
        all_coupons = tuple(coupons)
        all_coupon_price_bases = tuple(coupon_price_bases)
        all_cashback_rules = tuple(cashback_rules)
        _validate_coupons(all_coupons, all_coupon_price_bases)
        _validate_cashback_rules(all_cashback_rules)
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
        stale_offers = tuple(
            offer
            for offer in all_offers
            if offer.order_group.source in failing_sources or offer.is_older_than(STALE_AFTER, planned_at)
        )
        stale_ids = {offer.offer_id for offer in stale_offers}
        accepted_age_offers = (
            all_offers if include_stale else tuple(offer for offer in all_offers if offer.offer_id not in stale_ids)
        )
        undated_ids = (
            frozenset[OfferId]()
            if deadline is None
            else frozenset(offer.offer_id for offer in all_offers if offer.expected_arrival is None)
        )
        allowed_offers = tuple(offer for offer in accepted_age_offers if offer.offer_id not in undated_ids)
        # Each list below holds the offers that one remedy alone would add: including stale offers, or no deadline.
        dated_stale_offers = [offer for offer in stale_offers if offer.offer_id not in undated_ids]
        undated_offers = [offer for offer in accepted_age_offers if offer.offer_id in undated_ids]
        unfulfillable_lines: list[UnfulfillableLine] = []
        covered_lines: list[Line] = []
        line_offer_ids: set[OfferId] = set()
        for line in lines:
            if line.rejection is not None:
                unfulfillable_lines.append(UnfulfillableLine.of(line, _reason_of(line.rejection)))
                continue
            candidates = _candidates(line, allowed_offers)
            unfulfillable = _unfulfillable(line, candidates, dated_stale_offers, undated_offers)
            if unfulfillable is not None:
                unfulfillable_lines.append(unfulfillable)
                continue
            covered_lines.append(line)
            line_offer_ids.update(offer.offer_id for offer in candidates)

        line_offers = tuple(offer for offer in allowed_offers if offer.offer_id in line_offer_ids)
        rules_by_group = {rule.order_group: rule for rule in shipping_rules}
        groups_without_rules = sorted(
            {offer.order_group for offer in line_offers if offer.order_group not in rules_by_group},
            key=lambda group: group.sort_key,
        )
        if groups_without_rules:
            return Err(MissingShippingRules(tuple(groups_without_rules)))

        used_groups = {offer.order_group for offer in line_offers}
        all_useful_extras = tuple(useful_extras)
        requested_products = _products_of(lines)
        on_time_offers = [offer for offer in allowed_offers if deadline is None or offer.days_late(deadline) == 0]
        extra_offer_ids = {
            offer.offer_id
            for extra in all_useful_extras
            for offer in _extra_candidates(extra, on_time_offers, requested_products)
            if offer.order_group in used_groups
        }
        candidate_offers = tuple(
            offer for offer in allowed_offers if offer.offer_id in line_offer_ids | extra_offer_ids
        )
        usable_coupons = sorted(
            (
                coupon
                for coupon in _with_eligible_offer(all_coupons, candidate_offers)
                if not coupon.is_failed and not coupon.is_expired_at(planned_at)
            ),
            key=lambda coupon: (coupon.order_group.sort_key, coupon.code.value),
        )
        used_sources = {group.source for group in used_groups}
        usable_cashback_rules = sorted(
            (
                rule
                for rule in all_cashback_rules
                if rule.provider_enabled and not rule.is_expired_at(planned_at) and rule.source in used_sources
            ),
            key=lambda rule: (rule.source, rule.kind.value, rule.provider),
        )
        return Ok(
            cls(
                lines=tuple(covered_lines),
                offers=candidate_offers,
                shipping_rules=tuple(rule for group, rule in rules_by_group.items() if group in used_groups),
                coupons=tuple(usable_coupons),
                coupon_price_bases=tuple(rule for rule in all_coupon_price_bases if rule.source in used_sources),
                cashback_rules=tuple(usable_cashback_rules),
                useful_extras=all_useful_extras,
                stale_offer_ids=frozenset(offer.offer_id for offer in candidate_offers if offer.offer_id in stale_ids),
                deadline=deadline,
                unfulfillable_lines=tuple(unfulfillable_lines),
                requested_products=requested_products,
            )
        )

    def without_lines(self, line_numbers: Set[int]) -> PlanProblem:
        """The same problem without some of its lines, and without the offers and coupons that only they could use."""
        lines = tuple(line for line in self.lines if line.line_number not in line_numbers)
        line_offers = [offer for offer in self.offers if any(line.accepts(offer) for line in lines)]
        used_groups = {offer.order_group for offer in line_offers}
        offer_ids = {offer.offer_id for offer in line_offers} | {
            offer.offer_id
            for useful_extra in self.useful_extras
            for offer in self.candidate_offers_for_extra(useful_extra)
            if offer.order_group in used_groups
        }
        offers = tuple(offer for offer in self.offers if offer.offer_id in offer_ids)
        return replace(self, lines=lines, offers=offers, coupons=_with_eligible_offer(self.coupons, offers))

    def candidate_offers_for(self, line: Line) -> tuple[Offer, ...]:
        return _candidates(line, self.offers)

    def candidate_offers_for_extra(self, useful_extra: UsefulExtra) -> tuple[Offer, ...]:
        return _extra_candidates(useful_extra, self.offers, self.requested_products)

    def days_late(self, offer: Offer) -> int:
        """0 without a deadline: nothing is late then."""
        return 0 if self.deadline is None else offer.days_late(self.deadline)

    def order_groups(self) -> tuple[OrderGroup, ...]:
        return tuple(sorted({offer.order_group for offer in self.offers}, key=lambda group: group.sort_key))

    def shipping_rule_for(self, order_group: OrderGroup) -> ShippingRule:
        for rule in self.shipping_rules:
            if rule.order_group == order_group:
                return rule
        raise KeyError(order_group)

    def shipping_fee_for(self, order_group: OrderGroup) -> Money:
        """The fee charged when the order stays below its free-shipping threshold."""
        return self.shipping_rule_for(order_group).fee

    def shipping_for(self, order_group: OrderGroup, items_subtotal: Money) -> Money:
        return self.shipping_rule_for(order_group).shipping_for(items_subtotal)

    def offer(self, offer_id: OfferId) -> Offer:
        for candidate in self.offers:
            if candidate.offer_id == offer_id:
                return candidate
        raise KeyError(offer_id)

    def coupons_for(self, order_group: OrderGroup) -> tuple[Coupon, ...]:
        return tuple(coupon for coupon in self.coupons if coupon.order_group == order_group)

    def verified_coupons(self) -> tuple[Coupon, ...]:
        """The coupons of the primary total (BR-BP-13)."""
        return tuple(coupon for coupon in self.coupons if coupon.is_verified)

    def coupon(self, order_group: OrderGroup, code: CouponCode) -> Coupon:
        for candidate in self.coupons:
            if candidate.order_group == order_group and candidate.code == code:
                return candidate
        raise KeyError((order_group, code))

    def cashback_rules_for(self, order_group: OrderGroup) -> tuple[CashbackRule, ...]:
        return tuple(rule for rule in self.cashback_rules if rule.applies_to(order_group))

    def coupon_price_base_for(self, source: str) -> CouponPriceBase:
        for rule in self.coupon_price_bases:
            if rule.source == source:
                return rule.base
        return CouponPriceBase.PIX_PRICE

    def coupon_base_price_for(self, offer: Offer, payment_method: PaymentMethod) -> Money:
        """The unit price a coupon is computed on, shared by the solver and the domain (BR-DSC-8).

        A PIX-paid order at a "coupon on card price" source uses the card (1x) price, or the PIX price for a PIX-only
        listing; otherwise the coupon is computed on the price paid.
        """
        paid_price = offer.unit_price_for(payment_method)
        if paid_price is None:
            raise KeyError((offer.offer_id, payment_method))
        card_price = offer.unit_price_for(PaymentMethod.CARD)
        if (
            payment_method is PaymentMethod.PIX
            and self.coupon_price_base_for(offer.order_group.source) is CouponPriceBase.CARD_PRICE
            and card_price is not None
        ):
            return card_price
        return paid_price


def _validate_coupons(coupons: tuple[Coupon, ...], coupon_price_bases: tuple[CouponPriceBaseRule, ...]) -> None:
    """Inconsistent coupon input is a catalog or programming error, never a rejected plan."""
    seen_coupons: set[tuple[OrderGroup, CouponCode]] = set()
    multi_use_by_key: defaultdict[tuple[str, CouponCode], set[bool]] = defaultdict(set)
    for coupon in coupons:
        if (coupon.order_group, coupon.code) in seen_coupons:
            raise ValueError(f"two coupons {coupon.code.value} at {coupon.order_group.display_name}")
        seen_coupons.add((coupon.order_group, coupon.code))
        multi_use_by_key[coupon.usage_key].add(coupon.multi_use)
    for (source, code), multi_use_values in multi_use_by_key.items():
        if len(multi_use_values) > 1:
            raise ValueError(f"coupon {code.value} at {source} is both single-use and multi-use")
    seen_sources: set[str] = set()
    for rule in coupon_price_bases:
        if rule.source in seen_sources:
            raise ValueError(f"two coupon price bases for {rule.source}")
        seen_sources.add(rule.source)


def _validate_cashback_rules(rules: tuple[CashbackRule, ...]) -> None:
    """Inconsistent cashback input is a catalog or programming error, never a rejected plan."""
    seen_keys: set[tuple[str, str]] = set()
    sources_with_own_program: set[str] = set()
    enabled_by_provider: defaultdict[str, set[bool]] = defaultdict(set)
    for rule in rules:
        if rule.key in seen_keys:
            raise ValueError(f"two cashback rules of {rule.provider} at {rule.source}")
        seen_keys.add(rule.key)
        if rule.kind is CashbackKind.SOURCE_PROGRAM:
            if rule.source in sources_with_own_program:
                raise ValueError(f"two own cashback programs at {rule.source}")
            sources_with_own_program.add(rule.source)
        enabled_by_provider[rule.provider].add(rule.provider_enabled)
    for provider, enabled_values in enabled_by_provider.items():
        if len(enabled_values) > 1:
            raise ValueError(f"cashback provider {provider} is both enabled and disabled")


def _with_eligible_offer(coupons: Iterable[Coupon], offers: Sequence[Offer]) -> tuple[Coupon, ...]:
    return tuple(
        coupon
        for coupon in coupons
        if any(offer.order_group == coupon.order_group and coupon.covers(offer.product_id) for offer in offers)
    )


def _reason_of(rejection: LineRejection) -> UnfulfillableReason:
    match rejection:
        case LineRejection.IDENTIFIER_CONFLICT:
            return UnfulfillableReason.IDENTIFIER_CONFLICT
        case LineRejection.NO_USABLE_IDENTIFIER:
            return UnfulfillableReason.NO_USABLE_IDENTIFIER
        case LineRejection.AMBIGUOUS_MODEL:
            return UnfulfillableReason.AMBIGUOUS_MODEL


def _unfulfillable(
    line: Line, candidates: Sequence[Offer], dated_stale_offers: Iterable[Offer], undated_offers: Iterable[Offer]
) -> UnfulfillableLine | None:
    """The line with its reason when its own candidates cannot serve it, else None."""
    if not candidates:
        if _candidates(line, dated_stale_offers):
            return UnfulfillableLine.of(line, UnfulfillableReason.ONLY_STALE_OFFERS)
        if _candidates(line, undated_offers):
            return UnfulfillableLine.of(line, UnfulfillableReason.ONLY_UNDATED_OFFERS)
        return UnfulfillableLine.of(line, UnfulfillableReason.NO_OFFERS)
    known_units = [offer.available_units for offer in candidates if offer.available_units is not None]
    if len(known_units) == len(candidates) and sum(known_units) < line.quantity.units:
        return UnfulfillableLine.of(line, UnfulfillableReason.INSUFFICIENT_STOCK, sum(known_units))
    return None


def _candidates(entry: Line | UsefulExtra, offers: Iterable[Offer]) -> tuple[Offer, ...]:
    return tuple(
        sorted(
            (offer for offer in offers if entry.accepts(offer) and offer.available_units != 0),
            key=lambda offer: offer.offer_id,
        )
    )


def _extra_candidates(
    useful_extra: UsefulExtra, offers: Iterable[Offer], requested_products: frozenset[ProductId]
) -> tuple[Offer, ...]:
    return _candidates(useful_extra, (offer for offer in offers if offer.product_id not in requested_products))


def _products_of(lines: Iterable[Line]) -> frozenset[ProductId]:
    return frozenset(product_id for line in lines for product_id in line.accepted_products)


@dataclass(frozen=True, slots=True)
class Allocation:
    line_number: int | None  # None: one unit of the useful extra accepting the offer's product
    offer_id: OfferId
    payment_method: PaymentMethod
    units: Quantity


@dataclass(frozen=True, slots=True)
class CouponUse:
    """A solver decision: the coupon of this order group with this code is used (z[k] = 1)."""

    order_group: OrderGroup
    code: CouponCode


@dataclass(frozen=True, slots=True)
class SingleStoreSolution:
    """The cheapest way to buy every covered line in one order (BR-BP-26)."""

    allocations: tuple[Allocation, ...]
    coupon_uses: tuple[CouponUse, ...] = ()


@dataclass(frozen=True, slots=True)
class PlanSolution:
    allocations: tuple[Allocation, ...]
    proven_optimal: bool  # of coverage, lateness and real total, not of the tie-breaks or the single store
    coupon_uses: tuple[CouponUse, ...] = ()
    optimistic_coupon_uses: tuple[CouponUse, ...] | None = None  # None: unverified coupons change nothing
    uncovered_lines: frozenset[int] = frozenset()  # lines that cannot be bought together with the others
    single_store: SingleStoreSolution | None = None  # None: no order group sells every covered line, or none is proven
