package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.IntegrationEventRecorder
import com.tatudaki.store.integration.domain.NewIntegrationEvent
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import java.util.UUID
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.transaction.IllegalTransactionStateException
import org.springframework.transaction.support.TransactionTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.open-in-view=false", "spring.flyway.enabled=true", "qa.context=atomicity"],
)
class IntegrationEventAtomicityTest : PostgresIntegrationTest() {
    @Autowired lateinit var recorder: IntegrationEventRecorder

    @Autowired lateinit var tx: TransactionTemplate

    @Autowired lateinit var jdbc: JdbcTemplate

    @BeforeEach
    fun prepare() {
        jdbc.execute("create table if not exists qa_business (id uuid primary key)")
        jdbc.execute("truncate qa_business")
        jdbc.execute("truncate integration_event restart identity")
    }

    private fun businessChange(id: UUID, failAfterRecord: Boolean) = tx.executeWithoutResult {
        jdbc.update("insert into qa_business (id) values (?)", id)
        recorder.record(NewIntegrationEvent(id, "tatudaki.purchase-requests", "k", "t", byteArrayOf(1)))
        if (failAfterRecord) throw IllegalStateException("boom")
    }

    private fun count(table: String) = jdbc.queryForObject("select count(*) from $table", Int::class.java)

    @Test
    fun `a failure after record leaves neither the business row nor the event`() {
        shouldThrow<IllegalStateException> { businessChange(UUID.randomUUID(), failAfterRecord = true) }
        count("qa_business") shouldBe 0
        count("integration_event") shouldBe 0
    }

    @Test
    fun `a successful transaction commits both`() {
        val id = UUID.randomUUID()
        businessChange(id, failAfterRecord = false)
        count("qa_business") shouldBe 1
        count("integration_event") shouldBe 1
        jdbc.queryForObject("select event_id from integration_event", UUID::class.java) shouldBe id
    }

    @Test
    fun `an explicit rollback discards the event`() {
        tx.executeWithoutResult { status ->
            recorder.record(NewIntegrationEvent(UUID.randomUUID(), "t", "k", "y", byteArrayOf(1)))
            status.setRollbackOnly()
        }
        count("integration_event") shouldBe 0
    }

    @Test
    fun `record without a transaction fails with IllegalTransactionStateException`() {
        shouldThrow<IllegalTransactionStateException> {
            recorder.record(NewIntegrationEvent(UUID.randomUUID(), "t", "k", "y", byteArrayOf(1)))
        }
        count("integration_event") shouldBe 0
    }
}
