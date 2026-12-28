package br.com.tatudaki.contracts.v1

import com.google.protobuf.Timestamp

internal object Fixtures {
    val ts = Timestamp.newBuilder().setSeconds(1_800_000_000L).setNanos(5).build()

    val envelope = Envelope.newBuilder()
        .setMessageId("0b0c4d2e-6f6f-4e4e-8a8a-123456789abc")
        .setOccurredAt(ts)
        .setProducer(Producer.PRODUCER_STORE)
        .build()

    val identifier = ProductIdentifier.newBuilder()
        .setRole(IdentifierRole.IDENTIFIER_ROLE_MAIN)
        .setEan("7891234567895").setMpn("MPN-1").setBrand("Acme").setModel("X1")
        .build()

    val line = Line.newBuilder()
        .setLineId("L1").setQuantity(2).addIdentifiers(identifier).setUsedAllowed(false)
        .addRefs("ORD-1").addRefs("ORD-2")
        .build()

    val planItem = PlanItem.newBuilder()
        .setLineId("L1").setIdentifier(identifier).setQuantity(2).setUnitPrice("10.50")
        .addRefs("ORD-1").addRefs("ORD-2").setExpectedArrival("2027-01-15").setIsExtra(false)
        .build()

    val sourceOrder = SourceOrder.newBuilder()
        .setGroup("kabum").setPaymentMethod(PaymentMethod.PAYMENT_METHOD_PIX).addCoupons("OFF10")
        .setShipping("19.90").setShippingBasis(ShippingBasis.SHIPPING_BASIS_QUOTE)
        .setCashback("1.00").addItems(planItem)
        .build()

    val unfulfillable = UnfulfillableLine.newBuilder()
        .setLineId("L2").setReason(UnfulfillableReason.UNFULFILLABLE_REASON_INSUFFICIENT_STOCK)
        .addRefs("ORD-3").setAvailableUnits(1)
        .build()

    val purchaseRequest = PurchaseRequest.newBuilder()
        .setEnvelope(envelope).setRequestId("batch-1").setRevision(3)
        .setMode(PurchaseRequestMode.PURCHASE_REQUEST_MODE_PURCHASE)
        .setDeadline("2027-02-01").addLines(line)
        .build()

    val quoteRequest = QuoteRequest.newBuilder()
        .setEnvelope(envelope).setQuoteRequestId("q-1").addConfigurationRefs("cfg-9")
        .setMode(QuoteRequestMode.QUOTE_REQUEST_MODE_QUOTE).addLines(line)
        .build()

    val buyPlan = BuyPlan.newBuilder()
        .setEnvelope(envelope).setStatus(PlanStatus.PLAN_STATUS_PLANNED)
        .setRequestId("batch-1").setRevision(3).setPlanId("plan-1").setVersion(2)
        .addSourceOrders(sourceOrder).setPayNow("20.90").setCashback("1.00").setRealTotal("19.90")
        .setDeadlineMet(false)
        .addLateItems(LateItem.newBuilder().setLineId("L1").setRef("ORD-2"))
        .setIncomplete(true).addUnfulfillableLines(unfulfillable)
        .setDataAsOf(ts).setProvenOptimal(true).setSavings("-2.00")
        .build()

    val quote = Quote.newBuilder()
        .setEnvelope(envelope).setStatus(PlanStatus.PLAN_STATUS_REJECTED).setReason("no offers")
        .setQuoteRequestId("q-1").addSourceOrders(sourceOrder).setPayNow("1.00")
        .setCashback("0.00").setRealTotal("1.00").setIncomplete(false).setDataAsOf(ts)
        .setSavings("0.00")
        .build()

    val purchasesRecorded = PurchasesRecorded.newBuilder()
        .setEnvelope(envelope).setPlanId("plan-1").setVersion(2).setRequestId("batch-1")
        .setSourceOrderGroup("kabum").setAmountPaid("19.90").setPlacedAt(ts).setTracking("BR123")
        .addLineIds("L1").addRefs("ORD-1")
        .build()

    val byTopicMessage: Map<String, com.google.protobuf.Message> = linkedMapOf(
        "purchase_request" to purchaseRequest,
        "quote_request" to quoteRequest,
        "buy_plan" to buyPlan,
        "quote" to quote,
        "purchases_recorded" to purchasesRecorded,
    )
}
