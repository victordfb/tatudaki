package com.tatudaki.store.integration.domain

import java.util.UUID

interface InboundMessageLedger {
    /** True when [messageId] was not seen before. Requires an active transaction. */
    fun registerIfNew(messageId: UUID, topic: String): Boolean
}
