package com.tatudaki.store.admin.application.handler

import com.tatudaki.store.admin.application.command.RecordAdminLogoutCommand
import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.support.InMemoryAuditLog
import com.tatudaki.store.sharedkernel.infrastructure.FakeClock
import com.tatudaki.store.support.runSuspend
import io.kotest.matchers.shouldBe
import java.time.Instant
import org.junit.jupiter.api.Test

class RecordAdminLogoutHandlerTest {
    private val now = Instant.parse("2026-05-01T12:00:00Z")
    private val audit = InMemoryAuditLog()
    private val handler = RecordAdminLogoutHandler(audit, FakeClock(now))

    @Test
    fun `records admin logout with the actor, the clock time and SUCCESS`() {
        val result = runSuspend { handler.handle(RecordAdminLogoutCommand("admin")) }
        result.isRight() shouldBe true
        val entry = audit.entries.single()
        entry.action shouldBe "admin.logout"
        entry.actor shouldBe "admin"
        entry.subjectType shouldBe "admin_session"
        entry.subjectId shouldBe "admin"
        entry.outcome shouldBe AuditOutcome.SUCCESS
        entry.occurredAt shouldBe now
        entry.reason shouldBe null
    }

    @Test
    fun `the optional reason is kept`() {
        runSuspend { handler.handle(RecordAdminLogoutCommand("admin", "end of shift")) }
        audit.entries.single().reason shouldBe "end of shift"
    }

    @Test
    fun `a failing recorder propagates so the caller can log it`() {
        audit.failOnRecord = IllegalStateException("boom")
        io.kotest.assertions.throwables.shouldThrow<IllegalStateException> {
            runSuspend { handler.handle(RecordAdminLogoutCommand("admin")) }
        }
    }
}
