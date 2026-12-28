package com.tatudaki.store.admin.domain

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import java.time.Instant
import org.junit.jupiter.api.Test

class AuditEntryTest {
    private val now = Instant.parse("2026-05-01T12:00:00Z")

    private fun entry(
        actor: String = "admin",
        action: String = "catalog.rename",
        subjectType: String = "product",
        before: Map<String, Any?>? = null,
        after: Map<String, Any?>? = null,
    ) = AuditEntry(now, actor, action, subjectType, before = before, after = after)

    @Test
    fun `a minimal entry defaults to SUCCESS with no states`() {
        val e = entry()
        e.outcome shouldBe AuditOutcome.SUCCESS
        e.before shouldBe null
        e.after shouldBe null
        e.subjectId shouldBe null
        e.reason shouldBe null
    }

    @Test
    fun `state with a password key is refused in before and in after`() {
        shouldThrow<IllegalArgumentException> { entry(before = mapOf("password" to "x")) }
        shouldThrow<IllegalArgumentException> { entry(after = mapOf("password" to "x")) }
    }

    @Test
    fun `every secret-looking key is refused case-insensitively and as a substring`() {
        listOf("password", "PASSWORD", "Secret", "apiToken", "passwordHash", "credentials", "user_hash", "newPassword")
            .forEach { key ->
                shouldThrow<IllegalArgumentException> { entry(before = mapOf(key to "v")) }
            }
    }

    @Test
    fun `the refusal message names the key but not the value`() {
        val e = shouldThrow<IllegalArgumentException> { entry(after = mapOf("password" to "hunter2-value")) }
        e.message!!.contains("password") shouldBe true
        e.message!!.contains("hunter2-value") shouldBe false
    }

    @Test
    fun `ordinary keys are accepted`() {
        entry(before = mapOf("name" to "a", "price" to 10), after = mapOf("name" to "b", "price" to null))
    }

    @Test
    fun `blank actor, action and subject type are refused`() {
        shouldThrow<IllegalArgumentException> { entry(actor = "") }
        shouldThrow<IllegalArgumentException> { entry(actor = "  ") }
        shouldThrow<IllegalArgumentException> { entry(action = "") }
        shouldThrow<IllegalArgumentException> { entry(subjectType = " ") }
    }

    @Test
    fun `anonymous constant is the documented actor`() {
        AuditEntry.ANONYMOUS shouldBe "anonymous"
    }
}
