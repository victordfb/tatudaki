from dataclasses import dataclass
from decimal import Decimal
from uuid import UUID

from cava.core.planning.application.queries.get_plan import (
    BuyPlanView,
    CheapestPerItemView,
    ExtraItemView,
    LateItemView,
    PlannedItemView,
    SingleStoreView,
    SourceOrderView,
    UnfulfillableLineView,
)
from cava.core.planning.application.queries.list_plans import BuyPlanSummary
from cava.core.purchasing.application.queries.get_purchase_status import (
    AccuracyView,
    OrderStatusView,
    PurchaseStatusView,
)
from cava.core.shared_kernel.money import Money
from cava.desktop.formatting import (
    format_date,
    format_instant,
    format_money,
    format_percent,
    format_signed_money,
    format_signed_percent,
)
from cava.desktop.messages import describe_warning, payment_name, shipping_basis_name, unfulfillable_reason

OPTIMISTIC_TITLE = "Se cupons não verificados funcionarem"
VERIFIED_TITLE = "Com cupons verificados"
STALE_FLAG = "Dados desatualizados"
NOT_PROVEN_FLAG = "Pode existir um plano mais barato (tempo esgotado)"
INCOMPLETE_BANNER = "Plano incompleto: algumas linhas não podem ser compradas"
NOTHING_TO_BUY = "Nada a comprar"
NEWER_PLAN_NOTE = "Há um plano mais novo para esta lista."
DISMISSED_NOTE = "Lista dispensada."


@dataclass(frozen=True, slots=True)
class TotalsModel:
    title: str
    pay_now: str
    cashback: str
    real_total: str


@dataclass(frozen=True, slots=True)
class DeadlineModel:
    summary: str
    late_lines: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class UnfulfillableModel:
    line_number: int
    text: str


@dataclass(frozen=True, slots=True)
class SavingModel:
    single_store: str
    cheapest_per_item: str


@dataclass(frozen=True, slots=True)
class PurchaseStatusModel:
    """What was paid for one recorded order, against what the plan said."""

    paid: str
    deviation: str
    shipping_deviation: str | None
    tracking: str | None
    flag: str | None  # informational: the deviation is outside the accuracy target


@dataclass(frozen=True, slots=True)
class OrderModel:
    order_number: int
    title: str
    payment: str
    lines: tuple[str, ...]
    extras: tuple[str, ...]
    shipping: str
    coupons: tuple[str, ...]
    discount: str | None
    total: str
    cashback: str
    real_total: str
    arrival: str | None
    optimistic_total: str | None
    purchase: PurchaseStatusModel | None
    warnings: tuple[str, ...]
    can_mark_bought: bool


@dataclass(frozen=True, slots=True)
class HistoryRow:
    plan_id: UUID
    text: str


@dataclass(frozen=True, slots=True)
class PlanScreenModel:
    plan_id: UUID
    shopping_list_id: UUID
    title: str
    created: str
    data_as_of: str
    flags: tuple[str, ...]
    incomplete_banner: str | None
    orders: tuple[OrderModel, ...]
    orders_empty_text: str | None
    totals: TotalsModel
    optimistic_totals: TotalsModel
    deadline: DeadlineModel
    unfulfillable: tuple[UnfulfillableModel, ...]
    review_notice: str | None
    savings: SavingModel
    accuracy: str | None
    history: tuple[HistoryRow, ...]
    read_only: bool
    read_only_note: str | None
    can_replan: bool
    can_dismiss: bool


def build_plan_screen_model(
    plan: BuyPlanView, status: PurchaseStatusView | None, plans: tuple[BuyPlanSummary, ...]
) -> PlanScreenModel:
    """A pure function of the views; nothing here sends a request."""
    note = _read_only_note(plan, status, plans)
    read_only = note is not None
    recorded_here = status is not None and status.plan_id == plan.buy_plan_id
    statuses = {order.order_number: order for order in status.orders} if status is not None and recorded_here else {}
    orders = tuple(
        _order_model(number, order, statuses.get(number), status, can_mark=not read_only)
        for number, order in enumerate(plan.source_orders, start=1)
    )
    any_recorded = any(order.state == "recorded" for order in statuses.values())
    can_act = not read_only and status is not None and status.status == "to_buy" and any_recorded
    return PlanScreenModel(
        plan_id=plan.buy_plan_id,
        shopping_list_id=plan.shopping_list_id,
        title=plan.shopping_list_name,
        created=f"Plano criado em {format_instant(plan.created_at)}",
        data_as_of=_data_as_of(plan),
        flags=_flags(plan),
        incomplete_banner=None if plan.is_complete else INCOMPLETE_BANNER,
        orders=orders,
        orders_empty_text=None if orders else NOTHING_TO_BUY,
        totals=TotalsModel(
            VERIFIED_TITLE,
            format_money(plan.pay_now),
            format_money(plan.cashback),
            format_money(plan.real_total),
        ),
        optimistic_totals=TotalsModel(
            OPTIMISTIC_TITLE,
            format_money(plan.optimistic_pay_now),
            format_money(plan.optimistic_cashback),
            format_money(plan.optimistic_real_total),
        ),
        deadline=_deadline(plan),
        unfulfillable=tuple(_unfulfillable(line) for line in plan.unfulfillable_lines),
        review_notice=plan.awaiting_review_notice,
        savings=SavingModel(_single_store(plan.single_store), _cheapest_per_item(plan.cheapest_per_item)),
        accuracy=_accuracy(status.accuracy) if status is not None and any_recorded else None,
        history=tuple(HistoryRow(summary.buy_plan_id, _history_text(summary)) for summary in plans),
        read_only=read_only,
        read_only_note=note,
        can_replan=can_act,
        can_dismiss=can_act,
    )


def _read_only_note(
    plan: BuyPlanView, status: PurchaseStatusView | None, plans: tuple[BuyPlanSummary, ...]
) -> str | None:
    if status is not None and status.status == "dismissed":
        return f"Lista dispensada: {status.dismissal_reason}" if status.dismissal_reason else DISMISSED_NOTE
    if status is not None and status.plan_id is not None and status.plan_id != plan.buy_plan_id:
        return NEWER_PLAN_NOTE
    if status is None and any(
        summary.shopping_list_id == plan.shopping_list_id and summary.created_at > plan.created_at for summary in plans
    ):
        return NEWER_PLAN_NOTE
    return None


def _flags(plan: BuyPlanView) -> tuple[str, ...]:
    flags = []
    if plan.uses_stale_data:
        flags.append(STALE_FLAG)
    if plan.proven_optimal is False:
        flags.append(NOT_PROVEN_FLAG)
    return tuple(flags)


def _data_as_of(plan: BuyPlanView) -> str:
    if plan.data_as_of is None:
        return "Dados de: não registrado"
    return f"Dados de {format_instant(plan.data_as_of)}"


def _deadline(plan: BuyPlanView) -> DeadlineModel:
    if plan.deadline is None:
        return DeadlineModel("Sem prazo", ())
    prefix = f"Prazo {format_date(plan.deadline)}"
    if plan.deadline_met is None:
        return DeadlineModel(f"{prefix}: nada a comprar", ())
    if plan.deadline_met:
        return DeadlineModel(f"{prefix}: cumprido", ())
    return DeadlineModel(f"{prefix}: não cumprido", tuple(_late_line(item) for item in plan.late_items))


def _late_line(item: LateItemView) -> str:
    days = f"{item.days_late} {'dia' if item.days_late == 1 else 'dias'} de atraso"
    estimated = " (estimado)" if item.arrival_is_estimated else ""
    return f"{item.label} x{item.quantity}: chega em {format_date(item.expected_arrival)} ({days}){estimated}"


def _unfulfillable(line: UnfulfillableLineView) -> UnfulfillableModel:
    text = f"Linha {line.line_number}: {line.label} x{line.quantity} - {unfulfillable_reason(line)}"
    return UnfulfillableModel(line.line_number, text)


def _single_store(view: SingleStoreView | None) -> str:
    if view is None:
        return "Mais barato em uma loja só: nenhuma loja vende tudo"
    return (
        f"Mais barato em uma loja só ({view.display_name}): {format_money(view.total)}; "
        f"economia {format_money(view.saving)} ({format_percent(view.saving_percent)})"
    )


def _cheapest_per_item(view: CheapestPerItemView | None) -> str:
    if view is None:
        return "Mais barato item a item: indisponível para este plano"
    return (
        f"Mais barato item a item: {format_money(view.total)}; "
        f"economia {format_money(view.saving)} ({format_percent(view.saving_percent)})"
    )


def _history_text(summary: BuyPlanSummary) -> str:
    return (
        f"{summary.shopping_list_name} - {format_instant(summary.created_at)} - "
        f"Total real {format_money(summary.real_total)}"
    )


def _order_model(
    number: int,
    order: SourceOrderView,
    recorded: OrderStatusView | None,
    status: PurchaseStatusView | None,
    can_mark: bool,
) -> OrderModel:
    is_recorded = recorded is not None and recorded.state == "recorded"
    optimistic = order.optimistic
    differs = optimistic.total != order.total or optimistic.real_total != order.real_total
    return OrderModel(
        order_number=number,
        title=order.display_name,
        payment=payment_name(order.payment_method),
        lines=tuple(_item_line(item) for item in order.items),
        extras=tuple(_extra_line(extra) for extra in order.extras),
        shipping=_shipping(order),
        coupons=_coupons(order),
        discount=format_money(order.discount) if not order.discount.is_zero() else None,
        total=format_money(order.total),
        cashback=format_money(order.cashback),
        real_total=format_money(order.real_total),
        arrival=_arrival(order),
        optimistic_total=(
            f"{OPTIMISTIC_TITLE}: total {format_money(optimistic.total)}, "
            f"total real {format_money(optimistic.real_total)}"
            if differs
            else None
        ),
        purchase=_purchase(recorded, status.accuracy) if recorded is not None and status is not None else None,
        warnings=() if recorded is None or is_recorded else tuple(describe_warning(w) for w in recorded.warnings),
        can_mark_bought=can_mark and not is_recorded,
    )


def _item_line(item: PlannedItemView) -> str:
    return f"{item.quantity} x {item.line_label} - {format_money(item.unit_price)} cada = {format_money(item.subtotal)}"


def _extra_line(item: ExtraItemView) -> str:
    return (
        f"{item.quantity} x {item.label} (extra) - {format_money(item.unit_price)} cada = {format_money(item.subtotal)}"
    )


def _shipping(order: SourceOrderView) -> str:
    notes = []
    if order.shipping.is_zero():
        notes.append("frete grátis")
    basis = shipping_basis_name(order.shipping_basis)
    if basis is not None:
        notes.append(basis)
    suffix = f" ({', '.join(notes)})" if notes else ""
    return f"Frete: {format_money(order.shipping)}{suffix}"


def _coupons(order: SourceOrderView) -> tuple[str, ...]:
    lines = [f"cupom {coupon.code}: -{format_money(coupon.discount)}" for coupon in order.coupons]
    if order.free_shipping_coupon is not None:
        lines.append(f"cupom {order.free_shipping_coupon}: frete grátis")
    return tuple(lines)


def _arrival(order: SourceOrderView) -> str | None:
    items: list[PlannedItemView | ExtraItemView] = [*order.items, *order.extras]
    arrivals = [(item.expected_arrival, item.arrival_is_estimated) for item in items if item.expected_arrival]
    if not arrivals:
        return None
    latest = max(day for day, _ in arrivals)
    estimated = " (estimado)" if any(is_estimated for _, is_estimated in arrivals) else ""
    return f"Chegada prevista: {format_date(latest)}{estimated}"


def _purchase(recorded: OrderStatusView, accuracy: AccuracyView) -> PurchaseStatusModel | None:
    if recorded.state != "recorded" or recorded.amount_paid is None or recorded.deviation_amount is None:
        return None
    return PurchaseStatusModel(
        paid=f"Comprado: {format_money(recorded.amount_paid)} (previsto {format_money(recorded.planned_total)})",
        deviation=_deviation("Desvio", recorded.deviation_amount, recorded.deviation_percent),
        shipping_deviation=(
            None
            if recorded.shipping_deviation_amount is None
            else _deviation("Desvio do frete", recorded.shipping_deviation_amount, recorded.shipping_deviation_percent)
        ),
        tracking=None if not recorded.tracking else f"Rastreio: {recorded.tracking}",
        flag=_target_flag(recorded, accuracy),
    )


def _deviation(label: str, amount: Money, percent: Decimal | None) -> str:
    if percent is None:
        return f"{label}: {format_signed_money(amount)}"
    return f"{label}: {format_signed_money(amount)} ({format_signed_percent(percent)})"


def _target_flag(recorded: OrderStatusView, accuracy: AccuracyView) -> str | None:
    percent = recorded.deviation_percent
    if percent is None or abs(percent) <= accuracy.total_target_percent:
        return None
    return f"acima de {format_percent(accuracy.total_target_percent, 2)} do previsto"


def _accuracy(accuracy: AccuracyView) -> str:
    text = f"Precisão do plano: previsto {format_money(accuracy.planned)}; pago {format_money(accuracy.paid)}; "
    text += f"desvio {format_signed_money(accuracy.deviation_amount)}"
    if accuracy.deviation_percent is not None:
        text += f" ({format_signed_percent(accuracy.deviation_percent)})"
    return text
