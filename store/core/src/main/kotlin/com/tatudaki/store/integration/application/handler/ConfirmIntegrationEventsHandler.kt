package com.tatudaki.store.integration.application.handler

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.command.ConfirmIntegrationEventsCommand
import com.tatudaki.store.integration.application.command.ConfirmationResult
import com.tatudaki.store.integration.domain.IntegrationEventRepository
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.CommandHandler
import com.tatudaki.store.sharedkernel.domain.Clock
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

@Component
class ConfirmIntegrationEventsHandler(
    private val events: IntegrationEventRepository,
    private val clock: Clock,
) : CommandHandler<ConfirmIntegrationEventsCommand, ConfirmationResult> {
    @Transactional
    override suspend fun handle(request: ConfirmIntegrationEventsCommand): Either<AppError, ConfirmationResult> {
        if (request.eventIds.size > ConfirmIntegrationEventsCommand.MAX_IDS) {
            return AppError.Invalid("at most ${ConfirmIntegrationEventsCommand.MAX_IDS} event ids per call").left()
        }
        val ids = request.eventIds.toSet()
        if (ids.isEmpty()) return ConfirmationResult(0).right()
        return ConfirmationResult(events.confirm(ids, clock.now())).right()
    }
}
