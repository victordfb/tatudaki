package br.com.tatudaki.contracts.registry

data class TopicSubject(val topic: String, val message: String, val protoFile: String) {
    val subject: String get() = "$topic-value"
}

object Topics {
    private const val DIR = "tatudaki/contracts/v1"

    val all: List<TopicSubject> = listOf(
        TopicSubject("tatudaki.purchase-requests", "PurchaseRequest", "$DIR/purchase_request.proto"),
        TopicSubject("tatudaki.quote-requests", "QuoteRequest", "$DIR/quote_request.proto"),
        TopicSubject("tatudaki.cava.buy-plans", "BuyPlan", "$DIR/buy_plan.proto"),
        TopicSubject("tatudaki.cava.quotes", "Quote", "$DIR/quote.proto"),
        TopicSubject("tatudaki.cava.purchases-recorded", "PurchasesRecorded", "$DIR/purchases_recorded.proto"),
    )
}
