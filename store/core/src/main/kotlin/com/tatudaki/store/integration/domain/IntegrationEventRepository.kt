package com.tatudaki.store.integration.domain

import java.time.Instant
import java.util.UUID

interface IntegrationEventRepository {
    fun findPending(limit: Int): List<IntegrationEvent>

    fun confirm(ids: Set<UUID>, at: Instant): Int
}
