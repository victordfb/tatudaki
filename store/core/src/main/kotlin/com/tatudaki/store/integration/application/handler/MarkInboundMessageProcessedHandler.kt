package com.tatudaki.store.integration.application.handler

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.command.InboundMessageOutcome
import com.tatudaki.store.integration.application.command.MarkInboundMessageProcessedCommand
import com.tatudaki.store.integration.domain.InboundMessageLedger
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.CommandHandler
import org.springframework.stereotype.Component
import org.springframework.transaction.annotation.Transactional

@Component
class MarkInboundMessageProcessedHandler(
    private val ledger: InboundMessageLedger,
) : CommandHandler<MarkInboundMessageProcessedCommand, InboundMessageOutcome> {
    @Transactional
    override suspend fun handle(request: MarkInboundMessageProcessedCommand): Either<AppError, InboundMessageOutcome> {
        if (request.topic.isBlank()) return AppError.Invalid("topic must not be blank").left()
        val outcome = if (ledger.registerIfNew(request.messageId, request.topic)) {
            InboundMessageOutcome.FIRST_TIME
        } else {
            InboundMessageOutcome.DUPLICATE
        }
        return outcome.right()
    }
}
