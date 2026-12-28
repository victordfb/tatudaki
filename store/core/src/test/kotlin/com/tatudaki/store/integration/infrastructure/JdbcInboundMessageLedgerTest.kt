package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.InboundMessageLedger
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.transaction.IllegalTransactionStateException
import org.springframework.transaction.support.TransactionTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.open-in-view=false", "spring.flyway.enabled=true", "qa.context=ledger"],
)
class JdbcInboundMessageLedgerTest : PostgresIntegrationTest() {
    @Autowired lateinit var ledger: InboundMessageLedger

    @Autowired lateinit var tx: TransactionTemplate

    @Autowired lateinit var jdbc: JdbcTemplate

    @BeforeEach
    fun clean() {
        jdbc.execute("truncate processed_inbound_message")
    }

    private fun register(id: UUID, topic: String = "tatudaki.cava.quotes") =
        tx.execute { ledger.registerIfNew(id, topic) }!!

    private fun rows() = jdbc.queryForObject("select count(*) from processed_inbound_message", Int::class.java)

    @Test
    fun `first call is new and second is a duplicate with one row stored`() {
        val id = UUID.randomUUID()
        register(id) shouldBe true
        register(id) shouldBe false
        rows() shouldBe 1
    }

    @Test
    fun `the same id on another topic is still a duplicate`() {
        val id = UUID.randomUUID()
        register(id, "a") shouldBe true
        register(id, "b") shouldBe false
        jdbc.queryForObject("select topic from processed_inbound_message", String::class.java) shouldBe "a"
    }

    @Test
    fun `a rolled back registration leaves no row and a retry is new again`() {
        val id = UUID.randomUUID()
        tx.executeWithoutResult { status ->
            ledger.registerIfNew(id, "t") shouldBe true
            status.setRollbackOnly()
        }
        rows() shouldBe 0
        register(id) shouldBe true
    }

    @Test
    fun `a failure after registration rolls the ledger entry back`() {
        val id = UUID.randomUUID()
        shouldThrow<IllegalStateException> {
            tx.executeWithoutResult {
                ledger.registerIfNew(id, "t")
                throw IllegalStateException("effect failed")
            }
        }
        rows() shouldBe 0
    }

    @Test
    fun `outside a transaction it throws IllegalTransactionStateException`() {
        shouldThrow<IllegalTransactionStateException> { ledger.registerIfNew(UUID.randomUUID(), "t") }
        rows() shouldBe 0
    }

    @Test
    fun `twenty parallel calls with the same id give exactly one first time`() {
        val id = UUID.randomUUID()
        val pool = Executors.newFixedThreadPool(20)
        val start = CountDownLatch(1)
        try {
            val futures = (1..20).map { pool.submit<Boolean> { start.await(); register(id) } }
            start.countDown()
            val results = futures.map { it.get(60, TimeUnit.SECONDS) }
            results.count { it } shouldBe 1
            results.count { !it } shouldBe 19
        } finally {
            pool.shutdownNow()
        }
        rows() shouldBe 1
    }

    @Test
    fun `schema rejects a blank topic`() {
        shouldThrow<org.springframework.dao.DataAccessException> {
            jdbc.update("insert into processed_inbound_message (message_id, topic, processed_at) values (?, '', now())", UUID.randomUUID())
        }
    }
}
