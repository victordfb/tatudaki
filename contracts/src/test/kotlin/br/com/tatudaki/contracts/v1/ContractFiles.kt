package br.com.tatudaki.contracts.v1

import com.google.protobuf.Descriptors.FileDescriptor
import java.io.File

internal const val CONTRACT_PACKAGE = "tatudaki.contracts.v1"

internal val EXPECTED_PROTO_FILES = setOf(
    "envelope.proto",
    "product.proto",
    "plan.proto",
    "purchase_request.proto",
    "quote_request.proto",
    "buy_plan.proto",
    "quote.proto",
    "purchases_recorded.proto",
    "relay_gateway.proto",
)

internal val contractFiles: List<FileDescriptor> by lazy {
    listOf(
        Envelope.getDescriptor().file,
        Line.getDescriptor().file,
        PlanItem.getDescriptor().file,
        PurchaseRequest.getDescriptor().file,
        QuoteRequest.getDescriptor().file,
        BuyPlan.getDescriptor().file,
        Quote.getDescriptor().file,
        PurchasesRecorded.getDescriptor().file,
        IntegrationEvent.getDescriptor().file,
    ).distinct()
}

internal fun protoDir(): File = File("proto/tatudaki/contracts/v1")

internal fun protoSources(): Map<String, String> =
    protoDir().listFiles { f -> f.extension == "proto" }!!.associate { it.name to it.readText() }
