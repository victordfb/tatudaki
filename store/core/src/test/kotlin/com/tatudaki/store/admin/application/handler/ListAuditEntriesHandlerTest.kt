package com.tatudaki.store.admin.application.handler

import arrow.core.Either
import com.tatudaki.store.admin.application.query.ListAuditEntriesQuery
import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.support.InMemoryAuditLog
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.support.runSuspend
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import java.time.Instant
import org.junit.jupiter.api.Test

class ListAuditEntriesHandlerTest {
    private val base = Instant.parse("2026-05-01T12:00:00Z")
    private val audit = InMemoryAuditLog()
    private val handler = ListAuditEntriesHandler(audit)

    private fun add(minute: Long, subjectId: String? = "x", outcome: AuditOutcome = AuditOutcome.SUCCESS) {
        audit.record(
            AuditEntry(
                occurredAt = base.plusSeconds(minute * 60),
                actor = "admin",
                action = "a.b",
                subjectType = "thing",
                subjectId = subjectId,
                outcome = outcome,
                reason = "r$minute",
            ),
        )
    }

    private fun list(limit: Int? = null) = runSuspend {
        handler.handle(if (limit == null) ListAuditEntriesQuery() else ListAuditEntriesQuery(limit))
    }

    @Test
    fun `default limit is 50 and the maximum is 200`() {
        ListAuditEntriesQuery().limit shouldBe 50
        ListAuditEntriesQuery.MAX_LIMIT shouldBe 200
    }

    @Test
    fun `returns newest first`() {
        add(1)
        add(3)
        add(2)
        list().getOrNull()!!.map { it.reason } shouldBe listOf("r3", "r2", "r1")
    }

    @Test
    fun `applies the limit`() {
        (1..10L).forEach { add(it) }
        list(3).getOrNull()!!.map { it.reason } shouldBe listOf("r10", "r9", "r8")
    }

    @Test
    fun `the default query caps at 50 rows`() {
        (1..60L).forEach { add(it) }
        list().getOrNull()!!.size shouldBe 50
    }

    @Test
    fun `limits 1 and 200 are accepted`() {
        add(1)
        list(1).isRight() shouldBe true
        list(200).isRight() shouldBe true
    }

    @Test
    fun `limits 0, 201 and negatives are Invalid and never reach the log`() {
        add(1)
        listOf(0, 201, -1, Int.MIN_VALUE, Int.MAX_VALUE).forEach {
            val result: Either<AppError, *> = list(it)
            result.leftOrNull().shouldBeInstanceOfInvalid()
        }
    }

    @Test
    fun `an empty log gives an empty list`() {
        list().getOrNull()!!.shouldBeEmpty()
    }

    @Test
    fun `maps subject, outcome and states to the view`() {
        add(1, subjectId = "42", outcome = AuditOutcome.DENIED)
        add(2, subjectId = null)
        val views = list().getOrNull()!!
        views[0].subject shouldBe "thing"
        views[1].subject shouldBe "thing:42"
        views[1].outcome shouldBe "DENIED"
        views[1].actor shouldBe "admin"
        views[1].action shouldBe "a.b"
        views[1].occurredAt shouldBe base.plusSeconds(60)
    }

    private fun AppError?.shouldBeInstanceOfInvalid() {
        (this is AppError.Invalid) shouldBe true
    }
}
