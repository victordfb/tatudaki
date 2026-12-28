"""Python twin of the JVM fixtures (contracts/src/test/kotlin/.../Fixtures.kt): same field values.

The generated stubs come from TATUDAKI_STUBS_DIR (default cava/build/generated).
"""

import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
STUBS_DIR = Path(os.environ.get("TATUDAKI_STUBS_DIR", REPO_ROOT / "cava" / "build" / "generated"))
sys.path.insert(0, str(STUBS_DIR))

from google.protobuf.timestamp_pb2 import Timestamp  # noqa: E402
from tatudaki.contracts.v1 import (  # noqa: E402
    buy_plan_pb2,
    envelope_pb2,
    plan_pb2,
    product_pb2,
    purchase_request_pb2,
    purchases_recorded_pb2,
    quote_pb2,
    quote_request_pb2,
)

GOLDEN_DIR = Path(__file__).resolve().parents[2] / "src" / "test" / "resources" / "roundtrip"


def _timestamp() -> Timestamp:
    return Timestamp(seconds=1_800_000_000, nanos=5)


def _envelope() -> envelope_pb2.Envelope:
    return envelope_pb2.Envelope(
        message_id="0b0c4d2e-6f6f-4e4e-8a8a-123456789abc",
        occurred_at=_timestamp(),
        producer=envelope_pb2.PRODUCER_STORE,
    )


def _identifier() -> product_pb2.ProductIdentifier:
    return product_pb2.ProductIdentifier(
        role=product_pb2.IDENTIFIER_ROLE_MAIN,
        ean="7891234567895",
        mpn="MPN-1",
        brand="Acme",
        model="X1",
    )


def _line() -> product_pb2.Line:
    return product_pb2.Line(
        line_id="L1",
        quantity=2,
        identifiers=[_identifier()],
        used_allowed=False,
        refs=["ORD-1", "ORD-2"],
    )


def _source_order() -> plan_pb2.SourceOrder:
    item = plan_pb2.PlanItem(
        line_id="L1",
        identifier=_identifier(),
        quantity=2,
        unit_price="10.50",
        refs=["ORD-1", "ORD-2"],
        expected_arrival="2027-01-15",
        is_extra=False,
    )
    return plan_pb2.SourceOrder(
        group="kabum",
        payment_method=plan_pb2.PAYMENT_METHOD_PIX,
        coupons=["OFF10"],
        shipping="19.90",
        shipping_basis=plan_pb2.SHIPPING_BASIS_QUOTE,
        cashback="1.00",
        items=[item],
    )


def purchase_request() -> purchase_request_pb2.PurchaseRequest:
    return purchase_request_pb2.PurchaseRequest(
        envelope=_envelope(),
        request_id="batch-1",
        revision=3,
        mode=purchase_request_pb2.PURCHASE_REQUEST_MODE_PURCHASE,
        deadline="2027-02-01",
        lines=[_line()],
    )


def quote_request() -> quote_request_pb2.QuoteRequest:
    return quote_request_pb2.QuoteRequest(
        envelope=_envelope(),
        quote_request_id="q-1",
        configuration_refs=["cfg-9"],
        mode=quote_request_pb2.QUOTE_REQUEST_MODE_QUOTE,
        lines=[_line()],
    )


def buy_plan() -> buy_plan_pb2.BuyPlan:
    return buy_plan_pb2.BuyPlan(
        envelope=_envelope(),
        status=plan_pb2.PLAN_STATUS_PLANNED,
        request_id="batch-1",
        revision=3,
        plan_id="plan-1",
        version=2,
        source_orders=[_source_order()],
        pay_now="20.90",
        cashback="1.00",
        real_total="19.90",
        deadline_met=False,
        late_items=[plan_pb2.LateItem(line_id="L1", ref="ORD-2")],
        incomplete=True,
        unfulfillable_lines=[
            plan_pb2.UnfulfillableLine(
                line_id="L2",
                reason=plan_pb2.UNFULFILLABLE_REASON_INSUFFICIENT_STOCK,
                refs=["ORD-3"],
                available_units=1,
            )
        ],
        data_as_of=_timestamp(),
        proven_optimal=True,
        savings="-2.00",
    )


def quote() -> quote_pb2.Quote:
    return quote_pb2.Quote(
        envelope=_envelope(),
        status=plan_pb2.PLAN_STATUS_REJECTED,
        reason="no offers",
        quote_request_id="q-1",
        source_orders=[_source_order()],
        pay_now="1.00",
        cashback="0.00",
        real_total="1.00",
        incomplete=False,
        data_as_of=_timestamp(),
        savings="0.00",
    )


def purchases_recorded() -> purchases_recorded_pb2.PurchasesRecorded:
    return purchases_recorded_pb2.PurchasesRecorded(
        envelope=_envelope(),
        plan_id="plan-1",
        version=2,
        request_id="batch-1",
        source_order_group="kabum",
        amount_paid="19.90",
        placed_at=_timestamp(),
        tracking="BR123",
        line_ids=["L1"],
        refs=["ORD-1"],
    )


FIXTURES = {
    "purchase_request": purchase_request,
    "quote_request": quote_request,
    "buy_plan": buy_plan,
    "quote": quote,
    "purchases_recorded": purchases_recorded,
}
