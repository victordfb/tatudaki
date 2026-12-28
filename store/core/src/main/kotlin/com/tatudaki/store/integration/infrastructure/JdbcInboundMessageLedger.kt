package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.InboundMessageLedger
import com.tatudaki.store.sharedkernel.domain.Clock
import java.time.ZoneOffset
import java.util.UUID
import org.springframework.jdbc.core.simple.JdbcClient
import org.springframework.stereotype.Repository
import org.springframework.transaction.annotation.Propagation
import org.springframework.transaction.annotation.Transactional

@Repository
class JdbcInboundMessageLedger(
    private val jdbc: JdbcClient,
    private val clock: Clock,
) : InboundMessageLedger {
    @Transactional(propagation = Propagation.MANDATORY)
    override fun registerIfNew(messageId: UUID, topic: String): Boolean = jdbc.sql(
        """
        insert into processed_inbound_message (message_id, topic, processed_at)
        values (:id, :topic, :at)
        on conflict (message_id) do nothing
        """.trimIndent(),
    )
        .param("id", messageId)
        .param("topic", topic)
        .param("at", clock.now().atOffset(ZoneOffset.UTC))
        .update() == 1
}
