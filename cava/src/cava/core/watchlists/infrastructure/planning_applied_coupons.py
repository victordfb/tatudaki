from uuid import UUID

from cava.core.planning.application.queries.get_plan import GetPlan
from cava.core.shared_kernel.messaging import Mediator
from cava.core.shared_kernel.result import Err, Ok
from cava.core.watchlists.application.ports.coupon_sources import CouponUse
from cava.core.watchlists.domain.coupon_lowering import CouponKey


class PlanningAppliedCoupons:
    def __init__(self, mediator: Mediator) -> None:
        self._mediator = mediator

    def of_plan(self, plan_id: UUID) -> tuple[CouponUse, ...]:
        match self._mediator.send(GetPlan(plan_id)):
            case Ok(plan):
                uses: dict[CouponKey, CouponUse] = {}
                for order in plan.source_orders:
                    codes = [coupon.code for coupon in order.coupons]
                    if order.free_shipping_coupon is not None:
                        codes.append(order.free_shipping_coupon)
                    for code in codes:
                        key = CouponKey.of(order.source, code)
                        uses.setdefault(key, CouponUse(key, order.source, key.code))
                return tuple(uses[key] for key in sorted(uses))
            case Err(error):
                raise RuntimeError(f"cannot read the plan {plan_id}: {error.message}")
