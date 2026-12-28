package br.com.tatudaki.contracts.v1

import com.google.protobuf.Descriptors.Descriptor
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import org.junit.jupiter.api.Test

class RoundTripTest {

    @Test
    fun `PurchaseRequest round trips`() {
        PurchaseRequest.parseFrom(Fixtures.purchaseRequest.toByteArray()) shouldBe Fixtures.purchaseRequest
    }

    @Test
    fun `QuoteRequest round trips`() {
        QuoteRequest.parseFrom(Fixtures.quoteRequest.toByteArray()) shouldBe Fixtures.quoteRequest
    }

    @Test
    fun `BuyPlan round trips`() {
        val parsed = BuyPlan.parseFrom(Fixtures.buyPlan.toByteArray())
        parsed shouldBe Fixtures.buyPlan
        parsed.savings shouldBe "-2.00"
        parsed.getSourceOrders(0).getItems(0).unitPrice shouldBe "10.50"
        parsed.getUnfulfillableLines(0).availableUnits shouldBe 1
    }

    @Test
    fun `Quote round trips`() {
        val parsed = Quote.parseFrom(Fixtures.quote.toByteArray())
        parsed shouldBe Fixtures.quote
        parsed.reason shouldBe "no offers"
    }

    @Test
    fun `PurchasesRecorded round trips`() {
        PurchasesRecorded.parseFrom(Fixtures.purchasesRecorded.toByteArray()) shouldBe Fixtures.purchasesRecorded
    }

    @Test
    fun `a different value is not equal after round trip`() {
        val other = Fixtures.purchaseRequest.toBuilder().setRevision(4).build()
        PurchaseRequest.parseFrom(other.toByteArray()) shouldNotBe Fixtures.purchaseRequest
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
            .setPayload(Fixtures.purchaseRequest.toByteString()).setType(PurchaseRequest.getDescriptor().fullName)
            .build()
        val parsed = IntegrationEvent.parseFrom(event.toByteArray())
        PurchaseRequest.parseFrom(parsed.payload) shouldBe Fixtures.purchaseRequest
    }
}
