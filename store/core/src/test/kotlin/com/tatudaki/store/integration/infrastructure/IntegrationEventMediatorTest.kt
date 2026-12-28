package com.tatudaki.store.integration.infrastructure

import arrow.core.Either
import com.tatudaki.store.integration.application.command.ConfirmIntegrationEventsCommand
import com.tatudaki.store.integration.application.command.ConfirmationResult
import com.tatudaki.store.integration.application.command.InboundMessageOutcome
import com.tatudaki.store.integration.application.command.MarkInboundMessageProcessedCommand
import com.tatudaki.store.integration.application.query.PendingIntegrationEventsQuery
import com.tatudaki.store.integration.domain.IntegrationEventRecorder
import com.tatudaki.store.integration.domain.NewIntegrationEvent
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import com.tatudaki.store.support.runSuspend
import com.trendyol.kediatr.Mediator
import io.kotest.matchers.shouldBe
import java.util.UUID
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.transaction.support.TransactionTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.open-in-view=false", "spring.flyway.enabled=true", "qa.context=mediator"],
)
class IntegrationEventMediatorTest : PostgresIntegrationTest() {
    @Autowired lateinit var mediator: Mediator

    @Autowired lateinit var recorder: IntegrationEventRecorder

    @Autowired lateinit var tx: TransactionTemplate

    @Autowired lateinit var jdbc: JdbcTemplate

    @BeforeEach
    fun clean() {
        jdbc.execute("truncate integration_event restart identity")
        jdbc.execute("truncate processed_inbound_message")
    }

    private fun record(id: UUID, payload: ByteArray = byteArrayOf(0, 5)) =
        tx.executeWithoutResult { recorder.record(NewIntegrationEvent(id, "tp", "k", "ty", payload)) }

    @Test
    fun `pending events are returned in order and confirmation is idempotent through the mediator`() {
        val e1 = UUID.randomUUID()
        val e2 = UUID.randomUUID()
        val e3 = UUID.randomUUID()
        listOf(e1, e2, e3).forEach { record(it) }

        runSuspend { mediator.send(ConfirmIntegrationEventsCommand(listOf(e1))) } shouldBe
            Either.Right(ConfirmationResult(1))
        runSuspend { mediator.send(ConfirmIntegrationEventsCommand(listOf(e1))) } shouldBe
            Either.Right(ConfirmationResult(0))

        val views = (runSuspend { mediator.send(PendingIntegrationEventsQuery()) } as Either.Right).value
        views.map { it.eventId } shouldBe listOf(e2, e3)
        views[0].payload.toList() shouldBe listOf<Byte>(0, 5)
        views[0].topic shouldBe "tp"
    }

    @Test
    fun `validation failures come back as Left through the mediator`() {
        val limit = runSuspend { mediator.send(PendingIntegrationEventsQuery(0)) }
        (limit as Either.Left).value.javaClass shouldBe AppError.Invalid::class.java
        val tooMany = runSuspend { mediator.send(ConfirmIntegrationEventsCommand(List(1001) { UUID.randomUUID() })) }
        (tooMany as Either.Left).value.javaClass shouldBe AppError.Invalid::class.java
    }

    @Test
    fun `the inbound command is first time then duplicate and persists one row`() {
        val id = UUID.randomUUID()
        runSuspend { mediator.send(MarkInboundMessageProcessedCommand(id, "tatudaki.cava.quotes")) } shouldBe
            Either.Right(InboundMessageOutcome.FIRST_TIME)
        runSuspend { mediator.send(MarkInboundMessageProcessedCommand(id, "tatudaki.cava.quotes")) } shouldBe
            Either.Right(InboundMessageOutcome.DUPLICATE)
        jdbc.queryForObject("select count(*) from processed_inbound_message", Int::class.java) shouldBe 1
        val blank = runSuspend { mediator.send(MarkInboundMessageProcessedCommand(id, " ")) }
        (blank as Either.Left).value.javaClass shouldBe AppError.Invalid::class.java
    }
}
