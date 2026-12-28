package com.tatudaki.store.integration.application.handler

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.query.PendingIntegrationEventView
import com.tatudaki.store.integration.application.query.PendingIntegrationEventsQuery
import com.tatudaki.store.integration.domain.IntegrationEventRepository
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.QueryHandler
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

@Component
class PendingIntegrationEventsHandler(
    private val events: IntegrationEventRepository,
) : QueryHandler<PendingIntegrationEventsQuery, List<PendingIntegrationEventView>> {
    @Transactional(readOnly = true)
    override suspend fun handle(
        request: PendingIntegrationEventsQuery,
    ): Either<AppError, List<PendingIntegrationEventView>> {
        if (request.limit !in 1..PendingIntegrationEventsQuery.MAX_LIMIT) {
            return AppError.Invalid("limit must be between 1 and ${PendingIntegrationEventsQuery.MAX_LIMIT}").left()
        }
        return events.findPending(request.limit).map {
            PendingIntegrationEventView(it.eventId, it.topic, it.key, it.type, it.payload, it.createdAt)
        }.right()
    }
}
