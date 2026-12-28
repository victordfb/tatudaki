package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.IntegrationEventRecorder
import com.tatudaki.store.integration.domain.IntegrationEventRepository
import com.tatudaki.store.integration.domain.NewIntegrationEvent
import com.tatudaki.store.sharedkernel.domain.Clock
import com.tatudaki.store.sharedkernel.infrastructure.FakeClock
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import java.time.Instant
import java.util.UUID
import javax.sql.DataSource
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.dao.DataAccessException
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.jdbc.core.simple.JdbcClient
import org.springframework.transaction.IllegalTransactionStateException
import org.springframework.transaction.support.TransactionTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.open-in-view=false", "spring.flyway.enabled=true", "qa.context=event-store"],
)
class JdbcIntegrationEventStoreTest : PostgresIntegrationTest() {
    @Autowired lateinit var recorder: IntegrationEventRecorder

    @Autowired lateinit var repository: IntegrationEventRepository

    @Autowired lateinit var tx: TransactionTemplate

    @Autowired lateinit var jdbc: JdbcTemplate

    @Autowired lateinit var dataSource: DataSource

    @Autowired lateinit var clock: Clock

    @BeforeEach
    fun clean() {
        jdbc.execute("truncate integration_event restart identity")
    }

    private fun event(id: UUID = UUID.randomUUID(), payload: ByteArray = byteArrayOf(1, 2, 3)) =
        NewIntegrationEvent(id, "tatudaki.purchase-requests", "key-$id", "tatudaki.contracts.v1.Thing", payload)

    private fun record(vararg events: NewIntegrationEvent) = tx.executeWithoutResult { events.forEach(recorder::record) }

    private fun confirmedAt(id: UUID): Instant? =
        jdbc.queryForObject("select confirmed_at from integration_event where event_id = ?", java.sql.Timestamp::class.java, id)
            ?.toInstant()

    @Test
    fun `pending events come back in recording order and confirmed ones are excluded`() {
        val e1 = event()
        val e2 = event()
        val e3 = event()
        record(e1)
        record(e2)
        record(e3)
        tx.execute { repository.confirm(setOf(e1.eventId), Instant.now()) } shouldBe 1
        repository.findPending(100).map { it.eventId } shouldBe listOf(e2.eventId, e3.eventId)
    }

    @Test
    fun `querying twice returns the same events`() {
        val e1 = event()
        record(e1)
        repository.findPending(100).map { it.eventId } shouldBe repository.findPending(100).map { it.eventId }
        repository.findPending(100).size shouldBe 1
    }

    @Test
    fun `limit returns the lowest sequences`() {
        val ids = (1..4).map { event() }
        ids.forEach { record(it) }
        val pending = repository.findPending(2)
        pending.map { it.eventId } shouldBe ids.take(2).map { it.eventId }
        (pending[0].sequence < pending[1].sequence) shouldBe true
    }

    @Test
    fun `an empty store returns an empty list`() {
        repository.findPending(100) shouldBe emptyList()
    }

    @Test
    fun `fields and payload bytes round trip including zero bytes`() {
        val payload = byteArrayOf(0, 1, 0, -1, 127, -128, 0)
        val e = event(payload = payload)
        record(e)
        val stored = repository.findPending(10).single()
        stored.eventId shouldBe e.eventId
        stored.topic shouldBe e.topic
        stored.key shouldBe e.key
        stored.type shouldBe e.type
        stored.payload.toList() shouldBe payload.toList()
        stored.confirmedAt shouldBe null
        val delta = java.time.Duration.between(clock.now(), stored.createdAt).abs()
        (delta < java.time.Duration.ofMinutes(1)) shouldBe true
    }

    @Test
    fun `a large binary payload round trips`() {
        val payload = ByteArray(200_000) { (it % 251).toByte() }
        record(event(payload = payload))
        repository.findPending(1).single().payload.contentEquals(payload) shouldBe true
    }

    @Test
    fun `createdAt is the injected clock time`() {
        val fixed = Instant.parse("2026-05-06T07:08:09.123456Z")
        val store = JdbcIntegrationEventStore(JdbcClient.create(dataSource), FakeClock(fixed))
        tx.executeWithoutResult { store.record(event()) }
        store.findPending(1).single().createdAt shouldBe fixed
    }

    @Test
    fun `confirming twice returns 1 then 0 and confirmed_at is unchanged`() {
        val e1 = event()
        val e2 = event()
        record(e1, e2)
        val first = Instant.parse("2026-06-01T10:00:00Z")
        val second = Instant.parse("2026-06-02T10:00:00Z")
        tx.execute { repository.confirm(setOf(e2.eventId), first) } shouldBe 1
        tx.execute { repository.confirm(setOf(e2.eventId), second) } shouldBe 0
        confirmedAt(e2.eventId) shouldBe first
        confirmedAt(e1.eventId) shouldBe null
    }

    @Test
    fun `confirming e3 and e1 in any order leaves e2 pending`() {
        val e1 = event()
        val e2 = event()
        val e3 = event()
        record(e1, e2, e3)
        tx.execute { repository.confirm(setOf(e3.eventId, e1.eventId), Instant.now()) } shouldBe 2
        repository.findPending(10).map { it.eventId } shouldBe listOf(e2.eventId)
    }

    @Test
    fun `unknown ids are ignored and not counted`() {
        val e1 = event()
        record(e1)
        tx.execute { repository.confirm(setOf(UUID.randomUUID(), e1.eventId, UUID.randomUUID()), Instant.now()) } shouldBe 1
        tx.execute { repository.confirm(setOf(UUID.randomUUID()), Instant.now()) } shouldBe 0
    }

    @Test
    fun `an empty id set confirms nothing`() {
        record(event())
        tx.execute { repository.confirm(emptySet(), Instant.now()) } shouldBe 0
        repository.findPending(10).size shouldBe 1
    }

    @Test
    fun `a thousand ids can be confirmed in one call`() {
        val events = (1..1000).map { event() }
        tx.executeWithoutResult { events.forEach(recorder::record) }
        tx.execute { repository.confirm(events.map { it.eventId }.toSet(), Instant.now()) } shouldBe 1000
        repository.findPending(10) shouldBe emptyList()
    }

    @Test
    fun `a duplicate event id throws and rolls the caller back`() {
        val e = event()
        record(e)
        shouldThrow<DataAccessException> { record(event(e.eventId)) }
        jdbc.queryForObject("select count(*) from integration_event", Int::class.java) shouldBe 1
    }

    @Test
    fun `record outside a transaction throws and stores nothing`() {
        shouldThrow<IllegalTransactionStateException> { recorder.record(event()) }
        jdbc.queryForObject("select count(*) from integration_event", Int::class.java) shouldBe 0
    }

    @Test
    fun `schema constraints reject blank values and an empty payload`() {
        val sql = "insert into integration_event (event_id, topic, event_key, type, payload, created_at) " +
            "values (?, ?, ?, ?, ?, now())"
        shouldThrow<DataAccessException> { jdbc.update(sql, UUID.randomUUID(), "", "k", "t", byteArrayOf(1)) }
        shouldThrow<DataAccessException> { jdbc.update(sql, UUID.randomUUID(), "t", "", "t", byteArrayOf(1)) }
        shouldThrow<DataAccessException> { jdbc.update(sql, UUID.randomUUID(), "t", "k", "", byteArrayOf(1)) }
        shouldThrow<DataAccessException> { jdbc.update(sql, UUID.randomUUID(), "t", "k", "t", ByteArray(0)) }
    }

    @Test
    fun `the pending partial index exists`() {
        jdbc.queryForObject(
            "select count(*) from pg_indexes where indexname = 'integration_event_pending_idx' and indexdef like '%confirmed_at IS NULL%'",
            Int::class.java,
        ) shouldBe 1
    }
}
