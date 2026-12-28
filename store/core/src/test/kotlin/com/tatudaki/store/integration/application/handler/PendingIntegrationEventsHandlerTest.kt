package com.tatudaki.store.integration.application.handler

import arrow.core.Either
import arrow.core.left
import com.tatudaki.store.integration.application.query.PendingIntegrationEventsQuery
import com.tatudaki.store.integration.domain.IntegrationEvent
import com.tatudaki.store.integration.domain.IntegrationEventRepository
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.support.runSuspend
import io.kotest.matchers.shouldBe
import java.time.Instant
import java.util.UUID
import org.junit.jupiter.api.Test

class PendingIntegrationEventsHandlerTest {
    private val createdAt = Instant.parse("2026-02-03T04:05:06Z")

    private class FakeRepository(private val events: List<IntegrationEvent>) : IntegrationEventRepository {
        val limits = mutableListOf<Int>()

        override fun findPending(limit: Int): List<IntegrationEvent> {
            limits += limit
            return events
        }

        override fun confirm(ids: Set<UUID>, at: Instant): Int = error("not used")
    }

    private fun stored(sequence: Long, payload: ByteArray) = IntegrationEvent(
        sequence, UUID(0, sequence), "topic-$sequence", "key-$sequence", "type-$sequence", payload, createdAt, null,
    )

    private fun handle(repository: FakeRepository, query: PendingIntegrationEventsQuery) =
        runSuspend { PendingIntegrationEventsHandler(repository).handle(query) }

    @Test
    fun `the default limit is 100`() {
        PendingIntegrationEventsQuery().limit shouldBe 100
        val repository = FakeRepository(emptyList())
        handle(repository, PendingIntegrationEventsQuery())
        repository.limits shouldBe listOf(100)
    }

    @Test
    fun `limits 1 and 1000 are accepted and passed through`() {
        val repository = FakeRepository(emptyList())
        handle(repository, PendingIntegrationEventsQuery(1)).isRight() shouldBe true
        handle(repository, PendingIntegrationEventsQuery(1000)).isRight() shouldBe true
        repository.limits shouldBe listOf(1, 1000)
    }

    @Test
    fun `limits outside 1 to 1000 are Invalid and never reach the repository`() {
        val repository = FakeRepository(emptyList())
        listOf(0, -1, 1001, Int.MIN_VALUE, Int.MAX_VALUE).forEach { limit ->
            val result = handle(repository, PendingIntegrationEventsQuery(limit))
            (result is Either.Left && result.value is AppError.Invalid) shouldBe true
        }
        repository.limits shouldBe emptyList()
        handle(repository, PendingIntegrationEventsQuery(0)) shouldBe
            AppError.Invalid("limit must be between 1 and 1000").left()
    }

    @Test
    fun `an empty store returns an empty list`() {
        handle(FakeRepository(emptyList()), PendingIntegrationEventsQuery()).getOrNull() shouldBe emptyList()
    }

    @Test
    fun `events are mapped field by field keeping repository order and exact bytes`() {
        val first = stored(1, byteArrayOf(0, 1, 0))
        val second = stored(2, byteArrayOf(-1, 0, 127))
        val views = handle(FakeRepository(listOf(first, second)), PendingIntegrationEventsQuery()).getOrNull()!!
        views.map { it.eventId } shouldBe listOf(first.eventId, second.eventId)
        views.map { it.topic } shouldBe listOf("topic-1", "topic-2")
        views.map { it.key } shouldBe listOf("key-1", "key-2")
        views.map { it.type } shouldBe listOf("type-1", "type-2")
        views.map { it.createdAt } shouldBe listOf(createdAt, createdAt)
        views[0].payload.toList() shouldBe listOf<Byte>(0, 1, 0)
        views[1].payload.toList() shouldBe listOf<Byte>(-1, 0, 127)
    }

    private fun <A, B> Either<A, B>.getOrNull(): B? = (this as? Either.Right)?.value
}
