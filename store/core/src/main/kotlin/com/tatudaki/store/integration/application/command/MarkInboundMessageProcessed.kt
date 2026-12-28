package com.tatudaki.store.integration.application.command

import com.tatudaki.store.sharedkernel.application.Command
import java.util.UUID

data class MarkInboundMessageProcessedCommand(
    val messageId: UUID,
    val topic: String,
) : Command<InboundMessageOutcome>

enum class InboundMessageOutcome { FIRST_TIME, DUPLICATE }
