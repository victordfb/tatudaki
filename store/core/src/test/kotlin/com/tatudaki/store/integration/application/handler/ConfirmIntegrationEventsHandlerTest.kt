package com.tatudaki.store.integration.application.handler

import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.command.ConfirmIntegrationEventsCommand
import com.tatudaki.store.integration.application.command.ConfirmationResult
import com.tatudaki.store.integration.domain.IntegrationEvent
import com.tatudaki.store.integration.domain.IntegrationEventRepository
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.infrastructure.FakeClock
import com.tatudaki.store.support.runSuspend
import io.kotest.matchers.shouldBe
import java.time.Duration
import java.time.Instant
import java.util.UUID
import org.junit.jupiter.api.Test

class ConfirmIntegrationEventsHandlerTest {
    private val now = Instant.parse("2026-03-04T05:06:07Z")
    private val clock = FakeClock(now)

    private class FakeRepository(private val result: Int = 0) : IntegrationEventRepository {
        val calls = mutableListOf<Pair<Set<UUID>, Instant>>()

        override fun findPending(limit: Int): List<IntegrationEvent> = error("not used")

        override fun confirm(ids: Set<UUID>, at: Instant): Int {
            calls += ids to at
            return result
        }
    }

    private fun handle(repository: FakeRepository, ids: List<UUID>) =
        runSuspend { ConfirmIntegrationEventsHandler(repository, clock).handle(ConfirmIntegrationEventsCommand(ids)) }

    private fun ids(count: Int) = (1..count).map { UUID(0, it.toLong()) }

    @Test
    fun `an empty list returns zero without touching the repository`() {
        val repository = FakeRepository(result = 99)
        handle(repository, emptyList()) shouldBe ConfirmationResult(0).right()
        repository.calls shouldBe emptyList()
    }

    @Test
    fun `more than 1000 ids is Invalid and never reaches the repository`() {
        val repository = FakeRepository()
        handle(repository, ids(1001)) shouldBe AppError.Invalid("at most 1000 event ids per call").left()
        repository.calls shouldBe emptyList()
    }

    @Test
    fun `exactly 1000 ids is accepted`() {
        val repository = FakeRepository(result = 1000)
        handle(repository, ids(1000)) shouldBe ConfirmationResult(1000).right()
        repository.calls.single().first.size shouldBe 1000
    }

    @Test
    fun `duplicate ids are deduplicated before reaching the repository`() {
        val repository = FakeRepository(result = 2)
        val a = UUID(0, 1)
        val b = UUID(0, 2)
        handle(repository, listOf(a, b, a, a, b)) shouldBe ConfirmationResult(2).right()
        repository.calls.single().first shouldBe setOf(a, b)
    }

    @Test
    fun `1001 ids with duplicates is still Invalid because the limit is on the raw list`() {
        val repository = FakeRepository()
        val duplicated = List(1001) { UUID(0, 1) }
        handle(repository, duplicated) shouldBe AppError.Invalid("at most 1000 event ids per call").left()
    }

    @Test
    fun `the repository count is passed through, including zero`() {
        handle(FakeRepository(result = 3), ids(5)) shouldBe ConfirmationResult(3).right()
        handle(FakeRepository(result = 0), ids(5)) shouldBe ConfirmationResult(0).right()
    }

    @Test
    fun `the clock time is used as the confirmation instant`() {
        val repository = FakeRepository(result = 1)
        handle(repository, ids(1))
        clock.advance(Duration.ofMinutes(5))
        handle(repository, ids(1))
        repository.calls.map { it.second } shouldBe listOf(now, now.plus(Duration.ofMinutes(5)))
    }
}
