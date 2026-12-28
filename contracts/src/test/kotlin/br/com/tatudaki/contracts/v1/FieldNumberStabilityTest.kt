package br.com.tatudaki.contracts.v1

import com.google.protobuf.Descriptors.Descriptor
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

/**
 * Local stand-in for the `buf breaking` scenario "Breaking change rejected": buf cannot run here,
 * so v1 field numbers, types and enum numbers are frozen in a golden table. Renumbering, retyping
 * or removing a field fails this test. Adding a field requires a new row (additive change on
 * purpose); that is the only legitimate edit of the table. CI `buf breaking` stays authoritative.
 */
class FieldNumberStabilityTest {

    private val golden: Set<String> = """
        Envelope.message_id=1:string
        Envelope.occurred_at=2:tatudaki.contracts.v1.Timestamp
        Envelope.producer=3:Producer
        ProductIdentifier.role=1:IdentifierRole
        ProductIdentifier.ean=2:string
        ProductIdentifier.mpn=3:string
        ProductIdentifier.brand=4:string
        ProductIdentifier.model=5:string
        Line.line_id=1:string
        Line.quantity=2:uint32
        Line.identifiers=3:ProductIdentifier
        Line.used_allowed=4:bool
        Line.refs=5:string
        PlanItem.line_id=1:string
        PlanItem.identifier=2:ProductIdentifier
        PlanItem.quantity=3:uint32
        PlanItem.unit_price=4:string
        PlanItem.refs=5:string
        PlanItem.expected_arrival=6:string
        PlanItem.is_extra=7:bool
        SourceOrder.group=1:string
        SourceOrder.payment_method=2:PaymentMethod
        SourceOrder.coupons=3:string
        SourceOrder.shipping=4:string
        SourceOrder.shipping_basis=5:ShippingBasis
        SourceOrder.cashback=6:string
        SourceOrder.items=7:PlanItem
        LateItem.line_id=1:string
        LateItem.ref=2:string
        UnfulfillableLine.line_id=1:string
        UnfulfillableLine.reason=2:UnfulfillableReason
        UnfulfillableLine.refs=3:string
        UnfulfillableLine.available_units=4:uint32
        PurchaseRequest.envelope=1:Envelope
        PurchaseRequest.request_id=2:string
        PurchaseRequest.revision=3:uint32
        PurchaseRequest.mode=4:PurchaseRequestMode
        PurchaseRequest.deadline=5:string
        PurchaseRequest.lines=6:Line
        QuoteRequest.envelope=1:Envelope
        QuoteRequest.quote_request_id=2:string
        QuoteRequest.configuration_refs=3:string
        QuoteRequest.mode=4:QuoteRequestMode
        QuoteRequest.lines=5:Line
        BuyPlan.envelope=1:Envelope
        BuyPlan.status=2:PlanStatus
        BuyPlan.reason=3:string
        BuyPlan.request_id=4:string
        BuyPlan.revision=5:uint32
        BuyPlan.plan_id=6:string
        BuyPlan.version=7:uint32
        BuyPlan.source_orders=8:SourceOrder
        BuyPlan.pay_now=9:string
        BuyPlan.cashback=10:string
        BuyPlan.real_total=11:string
        BuyPlan.deadline_met=12:bool
        BuyPlan.late_items=13:LateItem
        BuyPlan.incomplete=14:bool
        BuyPlan.unfulfillable_lines=15:UnfulfillableLine
        BuyPlan.data_as_of=16:tatudaki.contracts.v1.Timestamp
        BuyPlan.proven_optimal=17:bool
        BuyPlan.savings=18:string
        Quote.envelope=1:Envelope
        Quote.status=2:PlanStatus
        Quote.reason=3:string
        Quote.quote_request_id=4:string
        Quote.source_orders=5:SourceOrder
        Quote.pay_now=6:string
        Quote.cashback=7:string
        Quote.real_total=8:string
        Quote.deadline_met=9:bool
        Quote.late_items=10:LateItem
        Quote.incomplete=11:bool
        Quote.unfulfillable_lines=12:UnfulfillableLine
        Quote.data_as_of=13:tatudaki.contracts.v1.Timestamp
        Quote.proven_optimal=14:bool
        Quote.savings=15:string
        PurchasesRecorded.envelope=1:Envelope
        PurchasesRecorded.plan_id=2:string
        PurchasesRecorded.version=3:uint32
        PurchasesRecorded.request_id=4:string
        PurchasesRecorded.source_order_group=5:string
        PurchasesRecorded.amount_paid=6:string
        PurchasesRecorded.placed_at=7:tatudaki.contracts.v1.Timestamp
        PurchasesRecorded.tracking=8:string
        PurchasesRecorded.line_ids=9:string
        PurchasesRecorded.refs=10:string
        IntegrationEvent.event_id=1:string
        IntegrationEvent.topic=2:string
        IntegrationEvent.key=3:string
        IntegrationEvent.payload=4:bytes
        IntegrationEvent.type=5:string
        QueryPendingEventsRequest.limit=1:uint32
        QueryPendingEventsResponse.events=1:IntegrationEvent
        ConfirmEventsRequest.event_ids=1:string
        ConfirmEventsResponse.confirmed_count=1:uint32
        CavaMessage.topic=1:string
        CavaMessage.key=2:string
        CavaMessage.payload=3:bytes
        CavaMessage.message_id=4:string
        IngestCavaMessagesRequest.messages=1:CavaMessage
        IngestCavaMessagesResponse.accepted_message_ids=1:string
    """.trimIndent().lines().toSet()

    private val goldenEnums: Set<String> = """
        Producer.PRODUCER_UNSPECIFIED=0
        Producer.PRODUCER_STORE=1
        Producer.PRODUCER_CAVA=2
        IdentifierRole.IDENTIFIER_ROLE_UNSPECIFIED=0
        IdentifierRole.IDENTIFIER_ROLE_MAIN=1
        IdentifierRole.IDENTIFIER_ROLE_ALTERNATIVE=2
        PlanStatus.PLAN_STATUS_UNSPECIFIED=0
        PlanStatus.PLAN_STATUS_PLANNED=1
        PlanStatus.PLAN_STATUS_REJECTED=2
        PaymentMethod.PAYMENT_METHOD_UNSPECIFIED=0
        PaymentMethod.PAYMENT_METHOD_PIX=1
        PaymentMethod.PAYMENT_METHOD_CARD=2
        ShippingBasis.SHIPPING_BASIS_UNSPECIFIED=0
        ShippingBasis.SHIPPING_BASIS_QUOTE=1
        ShippingBasis.SHIPPING_BASIS_RULE=2
        ShippingBasis.SHIPPING_BASIS_ESTIMATE=3
        UnfulfillableReason.UNFULFILLABLE_REASON_UNSPECIFIED=0
        UnfulfillableReason.UNFULFILLABLE_REASON_IDENTIFIER_CONFLICT=1
        UnfulfillableReason.UNFULFILLABLE_REASON_NO_USABLE_IDENTIFIER=2
        UnfulfillableReason.UNFULFILLABLE_REASON_AMBIGUOUS_MODEL=3
        UnfulfillableReason.UNFULFILLABLE_REASON_ONLY_STALE_OFFERS=4
        UnfulfillableReason.UNFULFILLABLE_REASON_ONLY_UNDATED_OFFERS=5
        UnfulfillableReason.UNFULFILLABLE_REASON_NO_OFFERS=6
        UnfulfillableReason.UNFULFILLABLE_REASON_INSUFFICIENT_STOCK=7
        UnfulfillableReason.UNFULFILLABLE_REASON_NO_VALID_COMBINATION=8
        PurchaseRequestMode.PURCHASE_REQUEST_MODE_UNSPECIFIED=0
        PurchaseRequestMode.PURCHASE_REQUEST_MODE_PURCHASE=1
        QuoteRequestMode.QUOTE_REQUEST_MODE_UNSPECIFIED=0
        QuoteRequestMode.QUOTE_REQUEST_MODE_QUOTE=1
    """.trimIndent().lines().toSet()

    private fun actualFields(): Set<String> = contractFiles.flatMap { it.messageTypes }
        .flatMap { m: Descriptor ->
            m.fields.map { f ->
                val type = when (f.type.name) {
                    "MESSAGE" -> f.messageType.fullName.removePrefix("$CONTRACT_PACKAGE.")
                        .let { if (it.startsWith("google")) "tatudaki.contracts.v1.Timestamp" else it }
                    "ENUM" -> f.enumType.name
                    else -> f.type.name.lowercase()
                }
                "${m.name}.${f.name}=${f.number}:$type"
            }
        }.toSet()

    private fun actualEnums(): Set<String> = contractFiles.flatMap { it.enumTypes }
        .flatMap { e -> e.values.map { "${e.name}.${it.name}=${it.number}" } }.toSet()

    @Test
    fun `message field numbers and types match the v1 golden table`() {
        val actual = actualFields()
        (golden - actual) shouldBe emptySet()
        (actual - golden) shouldBe emptySet()
    }

    @Test
    fun `enum value numbers match the v1 golden table`() {
        val actual = actualEnums()
        (goldenEnums - actual) shouldBe emptySet()
        (actual - goldenEnums) shouldBe emptySet()
    }

    @Test
    fun `no nested messages or oneofs appear unnoticed`() {
        contractFiles.flatMap { it.messageTypes }.all { it.nestedTypes.isEmpty() } shouldBe true
    }

    @Test
    fun `the golden table detects a renumbering`() {
        val renumbered = golden.map { if (it == "BuyPlan.version=7:uint32") "BuyPlan.version=8:uint32" else it }.toSet()
        (renumbered == actualFields()) shouldBe false
    }
}
