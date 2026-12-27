from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime

from cava.core.planning.domain.cashback import CashbackKind, CashbackRule
from cava.core.planning.domain.coupon import Coupon, CouponCode, CouponPriceBase, CouponPriceBaseRule
from cava.core.planning.domain.offer import STALE_AFTER, Offer, OfferId, PixDiscountRule, ShippingRule
from cava.core.planning.domain.shopping_list import Line, UsefulExtra
from cava.core.planning.domain.values import OrderGroup, PaymentMethod, ProductId, Quantity
from cava.core.shared_kernel.money import Money
from cava.core.shared_kernel.result import Err, Ok, Result


@dataclass(frozen=True, slots=True)
class LinesWithoutOffers:
    line_labels: tuple[str, ...]
    stale_only_labels: tuple[str, ...] = ()  # the lines above that including stale offers would give candidates to
    undated_only_labels: tuple[str, ...] = ()  # the lines above that offers without an arrival date would serve

    @property
    def message(self) -> str:
        message = "no offers for: " + ", ".join(self.line_labels)
        if self.stale_only_labels:
            message += f" (only stale offers for: {', '.join(self.stale_only_labels)})"
        if self.undated_only_labels:
            message += f" (only offers without an arrival date for: {', '.join(self.undated_only_labels)})"
        return message


@dataclass(frozen=True, slots=True)
class MissingShippingRules:
    order_groups: tuple[OrderGroup, ...]

    @property
    def message(self) -> str:
        return "no shipping fee for: " + ", ".join(group.display_name for group in self.order_groups)


type PlanProblemRejected = LinesWithoutOffers | MissingShippingRules


@dataclass(frozen=True, slots=True)
class PlanProblem:
    """The lines to cover, the offers that can cover them (valid pairs, §8), the shipping of their groups and the
    coupons usable on them.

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
    ) -> Result[PlanProblem, PlanProblemRejected]:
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
        candidates_by_line = {line.line_number: _candidates(line, allowed_offers) for line in lines}
        lines_without_offers = tuple(line for line in lines if not candidates_by_line[line.line_number])
        if lines_without_offers:
            # Each label group names lines that one remedy alone would serve: including stale offers, or no deadline.
            dated_stale_offers = [offer for offer in stale_offers if offer.offer_id not in undated_ids]
            undated_offers = [offer for offer in accepted_age_offers if offer.offer_id in undated_ids]
            return Err(
                LinesWithoutOffers(
                    tuple(line.label for line in lines_without_offers),
                    tuple(line.label for line in lines_without_offers if _candidates(line, dated_stale_offers)),
                    tuple(line.label for line in lines_without_offers if _candidates(line, undated_offers)),
                )
            )

        line_offer_ids = {offer.offer_id for candidates in candidates_by_line.values() for offer in candidates}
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
        line_products = _products_of(lines)
        on_time_offers = [offer for offer in allowed_offers if deadline is None or offer.days_late(deadline) == 0]
        extra_offer_ids = {
            offer.offer_id
            for extra in all_useful_extras
            for offer in _extra_candidates(extra, on_time_offers, line_products)
            if offer.order_group in used_groups
        }
        candidate_offers = tuple(
            offer for offer in allowed_offers if offer.offer_id in line_offer_ids | extra_offer_ids
        )
        usable_coupons = sorted(
            (
                coupon
                for coupon in all_coupons
                if not coupon.is_failed
                and not coupon.is_expired_at(planned_at)
                and any(
                    offer.order_group == coupon.order_group and coupon.covers(offer.product_id)
                    for offer in candidate_offers
                )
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
                lines=tuple(lines),
                offers=candidate_offers,
                shipping_rules=tuple(rule for group, rule in rules_by_group.items() if group in used_groups),
                coupons=tuple(usable_coupons),
                coupon_price_bases=tuple(rule for rule in all_coupon_price_bases if rule.source in used_sources),
                cashback_rules=tuple(usable_cashback_rules),
                useful_extras=all_useful_extras,
                stale_offer_ids=frozenset(offer.offer_id for offer in candidate_offers if offer.offer_id in stale_ids),
                deadline=deadline,
            )
        )

    def candidate_offers_for(self, line: Line) -> tuple[Offer, ...]:
        return _candidates(line, self.offers)

    def candidate_offers_for_extra(self, useful_extra: UsefulExtra) -> tuple[Offer, ...]:
        return _extra_candidates(useful_extra, self.offers, _products_of(self.lines))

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


def _candidates(entry: Line | UsefulExtra, offers: Iterable[Offer]) -> tuple[Offer, ...]:
    return tuple(
        sorted(
            (offer for offer in offers if entry.accepts(offer) and offer.available_units != 0),
            key=lambda offer: offer.offer_id,
        )
    )


def _extra_candidates(
    useful_extra: UsefulExtra, offers: Iterable[Offer], line_products: frozenset[ProductId]
) -> tuple[Offer, ...]:
    return _candidates(useful_extra, (offer for offer in offers if offer.product_id not in line_products))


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
class PlanSolution:
    allocations: tuple[Allocation, ...]
    proven_optimal: bool
    coupon_uses: tuple[CouponUse, ...] = ()
    optimistic_coupon_uses: tuple[CouponUse, ...] | None = None  # None: unverified coupons change nothing
