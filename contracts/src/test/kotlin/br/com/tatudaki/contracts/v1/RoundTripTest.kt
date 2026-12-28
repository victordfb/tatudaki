package br.com.tatudaki.contracts.v1

import com.google.protobuf.Descriptors.Descriptor
import com.google.protobuf.Timestamp
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import org.junit.jupiter.api.Test

class RoundTripTest {

    private val ts = Timestamp.newBuilder().setSeconds(1_800_000_000L).setNanos(5).build()

    private val envelope = Envelope.newBuilder()
        .setMessageId("0b0c4d2e-6f6f-4e4e-8a8a-123456789abc")
        .setOccurredAt(ts)
        .setProducer(Producer.PRODUCER_STORE)
        .build()

    private val identifier = ProductIdentifier.newBuilder()
        .setRole(IdentifierRole.IDENTIFIER_ROLE_MAIN)
        .setEan("7891234567895").setMpn("MPN-1").setBrand("Acme").setModel("X1")
        .build()

    private val line = Line.newBuilder()
        .setLineId("L1").setQuantity(2).addIdentifiers(identifier).setUsedAllowed(false)
        .addRefs("ORD-1").addRefs("ORD-2")
        .build()

    private val planItem = PlanItem.newBuilder()
        .setLineId("L1").setIdentifier(identifier).setQuantity(2).setUnitPrice("10.50")
        .addRefs("ORD-1").addRefs("ORD-2").setExpectedArrival("2027-01-15").setIsExtra(false)
        .build()

    private val sourceOrder = SourceOrder.newBuilder()
        .setGroup("kabum").setPaymentMethod(PaymentMethod.PAYMENT_METHOD_PIX).addCoupons("OFF10")
        .setShipping("19.90").setShippingBasis(ShippingBasis.SHIPPING_BASIS_QUOTE)
        .setCashback("1.00").addItems(planItem)
        .build()

    private val unfulfillable = UnfulfillableLine.newBuilder()
        .setLineId("L2").setReason(UnfulfillableReason.UNFULFILLABLE_REASON_INSUFFICIENT_STOCK)
        .addRefs("ORD-3").setAvailableUnits(1)
        .build()

    private val purchaseRequest = PurchaseRequest.newBuilder()
        .setEnvelope(envelope).setRequestId("batch-1").setRevision(3)
        .setMode(PurchaseRequestMode.PURCHASE_REQUEST_MODE_PURCHASE)
        .setDeadline("2027-02-01").addLines(line)
        .build()

    private val quoteRequest = QuoteRequest.newBuilder()
        .setEnvelope(envelope).setQuoteRequestId("q-1").addConfigurationRefs("cfg-9")
        .setMode(QuoteRequestMode.QUOTE_REQUEST_MODE_QUOTE).addLines(line)
        .build()

    private val buyPlan = BuyPlan.newBuilder()
        .setEnvelope(envelope).setStatus(PlanStatus.PLAN_STATUS_PLANNED)
        .setRequestId("batch-1").setRevision(3).setPlanId("plan-1").setVersion(2)
        .addSourceOrders(sourceOrder).setPayNow("20.90").setCashback("1.00").setRealTotal("19.90")
        .setDeadlineMet(false)
        .addLateItems(LateItem.newBuilder().setLineId("L1").setRef("ORD-2"))
        .setIncomplete(true).addUnfulfillableLines(unfulfillable)
        .setDataAsOf(ts).setProvenOptimal(true).setSavings("-2.00")
        .build()

    private val quote = Quote.newBuilder()
        .setEnvelope(envelope).setStatus(PlanStatus.PLAN_STATUS_REJECTED).setReason("no offers")
        .setQuoteRequestId("q-1").addSourceOrders(sourceOrder).setPayNow("1.00")
        .setCashback("0.00").setRealTotal("1.00").setIncomplete(false).setDataAsOf(ts)
        .setSavings("0.00")
        .build()

    private val purchasesRecorded = PurchasesRecorded.newBuilder()
        .setEnvelope(envelope).setPlanId("plan-1").setVersion(2).setRequestId("batch-1")
        .setSourceOrderGroup("kabum").setAmountPaid("19.90").setPlacedAt(ts).setTracking("BR123")
        .addLineIds("L1").addRefs("ORD-1")
        .build()

    @Test
    fun `PurchaseRequest round trips`() {
        PurchaseRequest.parseFrom(purchaseRequest.toByteArray()) shouldBe purchaseRequest
    }

    @Test
    fun `QuoteRequest round trips`() {
        QuoteRequest.parseFrom(quoteRequest.toByteArray()) shouldBe quoteRequest
    }

    @Test
    fun `BuyPlan round trips`() {
        val parsed = BuyPlan.parseFrom(buyPlan.toByteArray())
        parsed shouldBe buyPlan
        parsed.savings shouldBe "-2.00"
        parsed.getSourceOrders(0).getItems(0).unitPrice shouldBe "10.50"
        parsed.getUnfulfillableLines(0).availableUnits shouldBe 1
    }

    @Test
    fun `Quote round trips`() {
        val parsed = Quote.parseFrom(quote.toByteArray())
        parsed shouldBe quote
        parsed.reason shouldBe "no offers"
    }

    @Test
    fun `PurchasesRecorded round trips`() {
        PurchasesRecorded.parseFrom(purchasesRecorded.toByteArray()) shouldBe purchasesRecorded
    }

    @Test
    fun `a different value is not equal after round trip`() {
        val other = purchaseRequest.toBuilder().setRevision(4).build()
        PurchaseRequest.parseFrom(other.toByteArray()) shouldNotBe purchaseRequest
    }

    @Test
    fun `optional fields keep presence`() {
        val bare = BuyPlan.newBuilder().build()
        BuyPlan.parseFrom(bare.toByteArray()).hasSavings() shouldBe false
        BuyPlan.parseFrom(bare.toByteArray()).hasReason() shouldBe false
        val emptySavings = BuyPlan.newBuilder().setSavings("").build()
        BuyPlan.parseFrom(emptySavings.toByteArray()).hasSavings() shouldBe true
        PurchasesRecorded.parseFrom(PurchasesRecorded.newBuilder().build().toByteArray())
            .hasTracking() shouldBe false
        UnfulfillableLine.parseFrom(UnfulfillableLine.newBuilder().build().toByteArray())
            .hasAvailableUnits() shouldBe false
    }

    @Test
    fun `Envelope is field 1 of every top-level message`() {
        listOf(
            PurchaseRequest.getDescriptor(),
            QuoteRequest.getDescriptor(),
            BuyPlan.getDescriptor(),
            Quote.getDescriptor(),
            PurchasesRecorded.getDescriptor(),
        ).forEach { d: Descriptor ->
            val field = d.findFieldByNumber(1)
            (d.name to field.name) shouldBe (d.name to "envelope")
            (d.name to field.messageType.fullName) shouldBe (d.name to "tatudaki.contracts.v1.Envelope")
        }
    }

    @Test
    fun `Envelope has message_id, occurred_at and producer`() {
        Envelope.getDescriptor().fields.map { it.name to it.number }
            .shouldContainExactly("message_id" to 1, "occurred_at" to 2, "producer" to 3)
    }

    @Test
    fun `PurchaseRequest reserves number 7 and the name useful_extras`() {
        val proto = PurchaseRequest.getDescriptor().toProto()
        proto.reservedRangeList.map { it.start to it.end }.shouldContainExactly(7 to 8)
        proto.reservedNameList.shouldContainExactly("useful_extras")
        PurchaseRequest.getDescriptor().findFieldByName("useful_extras") shouldBe null
        PurchaseRequest.getDescriptor().findFieldByNumber(7) shouldBe null
    }

    @Test
    fun `Quote has no plan_id and no version, BuyPlan has them`() {
        Quote.getDescriptor().findFieldByName("plan_id") shouldBe null
        Quote.getDescriptor().findFieldByName("version") shouldBe null
        Quote.getDescriptor().findFieldByName("revision") shouldBe null
        BuyPlan.getDescriptor().findFieldByName("plan_id") shouldNotBe null
        BuyPlan.getDescriptor().findFieldByName("version") shouldNotBe null
    }

    @Test
    fun `both requests use the same Line type`() {
        val a = PurchaseRequest.getDescriptor().findFieldByName("lines").messageType
        val b = QuoteRequest.getDescriptor().findFieldByName("lines").messageType
        a shouldBe b
    }

    @Test
    fun `plan types are shared by BuyPlan and Quote`() {
        BuyPlan.getDescriptor().findFieldByName("source_orders").messageType shouldBe
            Quote.getDescriptor().findFieldByName("source_orders").messageType
        BuyPlan.getDescriptor().findFieldByName("unfulfillable_lines").messageType shouldBe
            Quote.getDescriptor().findFieldByName("unfulfillable_lines").messageType
    }

    @Test
    fun `enums have an UNSPECIFIED zero value`() {
        contractFiles.flatMap { it.enumTypes }.forEach { e ->
            (e.name to e.values[0].number) shouldBe (e.name to 0)
            (e.name to e.values[0].name.endsWith("_UNSPECIFIED")) shouldBe (e.name to true)
        }
    }

    @Test
    fun `gateway payload carries a serialized contract message`() {
        val event = IntegrationEvent.newBuilder()
            .setEventId("e1").setTopic("tatudaki.purchase-requests").setKey("batch-1")
            .setPayload(purchaseRequest.toByteString()).setType(PurchaseRequest.getDescriptor().fullName)
            .build()
        val parsed = IntegrationEvent.parseFrom(event.toByteArray())
        PurchaseRequest.parseFrom(parsed.payload) shouldBe purchaseRequest
    }
}
