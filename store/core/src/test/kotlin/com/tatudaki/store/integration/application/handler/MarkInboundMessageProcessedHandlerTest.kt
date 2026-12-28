package com.tatudaki.store.integration.application.handler

import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.command.InboundMessageOutcome
import com.tatudaki.store.integration.application.command.MarkInboundMessageProcessedCommand
import com.tatudaki.store.integration.domain.InboundMessageLedger
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.support.runSuspend
import io.kotest.matchers.shouldBe
import java.util.UUID
import org.junit.jupiter.api.Test

class MarkInboundMessageProcessedHandlerTest {
    private class FakeLedger : InboundMessageLedger {
        val seen = mutableSetOf<UUID>()
        val calls = mutableListOf<Pair<UUID, String>>()

        override fun registerIfNew(messageId: UUID, topic: String): Boolean {
            calls += messageId to topic
            return seen.add(messageId)
        }
    }

    private val ledger = FakeLedger()
    private val handler = MarkInboundMessageProcessedHandler(ledger)
    private val id = UUID(0, 7)

    private fun handle(messageId: UUID, topic: String) =
        runSuspend { handler.handle(MarkInboundMessageProcessedCommand(messageId, topic)) }

    @Test
    fun `a new message is FirstTime`() {
        handle(id, "tatudaki.cava.quotes") shouldBe InboundMessageOutcome.FIRST_TIME.right()
        ledger.calls shouldBe listOf(id to "tatudaki.cava.quotes")
    }

    @Test
    fun `the same message again is Duplicate`() {
        handle(id, "tatudaki.cava.quotes")
        handle(id, "tatudaki.cava.quotes") shouldBe InboundMessageOutcome.DUPLICATE.right()
    }

    @Test
    fun `the same id on another topic is still Duplicate`() {
        handle(id, "tatudaki.cava.quotes")
        handle(id, "tatudaki.cava.buy-plans") shouldBe InboundMessageOutcome.DUPLICATE.right()
    }

    @Test
    fun `a different id is FirstTime`() {
        handle(id, "t")
        handle(UUID(0, 8), "t") shouldBe InboundMessageOutcome.FIRST_TIME.right()
    }

    @Test
    fun `a blank topic is Invalid and never reaches the ledger`() {
        handle(id, "") shouldBe AppError.Invalid("topic must not be blank").left()
        handle(id, "   ") shouldBe AppError.Invalid("topic must not be blank").left()
        ledger.calls shouldBe emptyList()
    }
}
