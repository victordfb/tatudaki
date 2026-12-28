package com.tatudaki.store.admin.application.query

import com.tatudaki.store.sharedkernel.application.Query
import java.time.Instant

data class ListAuditEntriesQuery(val limit: Int = DEFAULT_LIMIT) : Query<List<AuditEntryView>> {
    companion object {
        const val DEFAULT_LIMIT = 50
        const val MAX_LIMIT = 200
    }
}

data class AuditEntryView(
    val occurredAt: Instant,
    val actor: String,
    val action: String,
    val subject: String,
    val outcome: String,
    val before: String?,
    val after: String?,
    val reason: String?,
)
