package com.tatudaki.store.integration.application.command

import com.tatudaki.store.sharedkernel.application.Command
import java.util.UUID

data class ConfirmIntegrationEventsCommand(val eventIds: List<UUID>) : Command<ConfirmationResult> {
    companion object {
        const val MAX_IDS = 1000
    }
}

data class ConfirmationResult(val confirmedCount: Int)
