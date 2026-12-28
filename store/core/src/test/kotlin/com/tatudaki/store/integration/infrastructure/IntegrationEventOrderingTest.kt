package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.IntegrationEventRecorder
import com.tatudaki.store.integration.domain.IntegrationEventRepository
import com.tatudaki.store.integration.domain.NewIntegrationEvent
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.matchers.shouldBe
import java.util.UUID
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.transaction.support.TransactionTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.open-in-view=false", "spring.flyway.enabled=true", "qa.context=ordering"],
)
class IntegrationEventOrderingTest : PostgresIntegrationTest() {
    @Autowired lateinit var recorder: IntegrationEventRecorder

    @Autowired lateinit var repository: IntegrationEventRepository

    @Autowired lateinit var tx: TransactionTemplate

    @Autowired lateinit var jdbc: JdbcTemplate

    @BeforeEach
    fun clean() {
        jdbc.execute("truncate integration_event restart identity")
    }

    private fun event(id: UUID) = NewIntegrationEvent(id, "t", "k", "y", byteArrayOf(1))

    @Test
    fun `a second writer blocks until the first commits and gets a higher sequence`() {
        val idA = UUID.randomUUID()
        val idB = UUID.randomUUID()
        val aRecorded = CountDownLatch(1)
        val releaseA = CountDownLatch(1)
        val bStarted = CountDownLatch(1)
        val bRecorded = AtomicBoolean(false)
        val pool = Executors.newFixedThreadPool(2)
        try {
            val a = pool.submit {
                tx.executeWithoutResult {
                    recorder.record(event(idA))
                    aRecorded.countDown()
                    releaseA.await(30, TimeUnit.SECONDS) shouldBe true
                }
            }
            aRecorded.await(30, TimeUnit.SECONDS) shouldBe true
            val b = pool.submit {
                tx.executeWithoutResult {
                    bStarted.countDown()
                    recorder.record(event(idB))
                    bRecorded.set(true)
                }
            }
            bStarted.await(30, TimeUnit.SECONDS) shouldBe true
            Thread.sleep(1000)
            bRecorded.get() shouldBe false
            repository.findPending(10) shouldBe emptyList()
            jdbc.queryForObject("select count(*) from integration_event", Int::class.java) shouldBe 0

            releaseA.countDown()
            a.get(30, TimeUnit.SECONDS)
            b.get(30, TimeUnit.SECONDS)

            bRecorded.get() shouldBe true
            val pending = repository.findPending(10)
            pending.map { it.eventId } shouldBe listOf(idA, idB)
            (pending[0].sequence < pending[1].sequence) shouldBe true
        } finally {
            releaseA.countDown()
            pool.shutdownNow()
        }
    }

    @Test
    fun `a rolled back writer does not block later writers and leaves no gap visible`() {
        val idA = UUID.randomUUID()
        val idB = UUID.randomUUID()
        tx.executeWithoutResult { status ->
            recorder.record(event(idA))
            status.setRollbackOnly()
        }
        tx.executeWithoutResult { recorder.record(event(idB)) }
        repository.findPending(10).map { it.eventId } shouldBe listOf(idB)
    }

    @Test
    fun `concurrent writers all commit with distinct increasing sequences matching commit order`() {
        val n = 10
        val pool = Executors.newFixedThreadPool(n)
        val start = CountDownLatch(1)
        try {
            val futures = (1..n).map {
                pool.submit {
                    start.await()
                    tx.executeWithoutResult { recorder.record(event(UUID.randomUUID())) }
                }
            }
            start.countDown()
            futures.forEach { it.get(60, TimeUnit.SECONDS) }
        } finally {
            pool.shutdownNow()
        }
        val sequences = repository.findPending(100).map { it.sequence }
        sequences.size shouldBe n
        sequences.toSet().size shouldBe n
        val byTransactionId = jdbc.queryForList(
            "select sequence from integration_event order by xmin::text::bigint",
            Long::class.java,
        )
        byTransactionId shouldBe sequences
    }
}
