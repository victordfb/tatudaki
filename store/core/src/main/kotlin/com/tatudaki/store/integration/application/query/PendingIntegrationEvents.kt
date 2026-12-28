package com.tatudaki.store.integration.application.query

import com.tatudaki.store.sharedkernel.application.Query
import java.time.Instant
import java.util.UUID

data class PendingIntegrationEventsQuery(val limit: Int = DEFAULT_LIMIT) : Query<List<PendingIntegrationEventView>> {
    companion object {
        const val DEFAULT_LIMIT = 100
        const val MAX_LIMIT = 1000
    }
}

class PendingIntegrationEventView(
    val eventId: UUID,
    val topic: String,
    val key: String,
    val type: String,
    val payload: ByteArray,
    val createdAt: Instant,
)
