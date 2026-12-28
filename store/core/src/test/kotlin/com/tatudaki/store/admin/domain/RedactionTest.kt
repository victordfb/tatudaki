package com.tatudaki.store.admin.domain

import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import com.tatudaki.store.admin.infrastructure.AdminProperties
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test

class RedactionTest {
    @Test
    fun `AuthenticateAdminCommand toString never shows the password`() {
        val text = AuthenticateAdminCommand("admin", "pw-very-secret").toString()
        text shouldNotContain "pw-very-secret"
        text shouldContain "admin"
    }

    @Test
    fun `AuthenticateAdminCommand with short password pw does not leak it either`() {
        AuthenticateAdminCommand("admin", "pw").toString() shouldNotContain "pw"
    }

    @Test
    fun `AdminAccount toString hides the hash`() {
        val text = AdminAccount("admin", "{bcrypt}\$2a\$12\$abcdefghijklmnopqrstuv", setOf(AdminRole.CATALOG_ADMIN)).toString()
        text shouldNotContain "bcrypt"
        text shouldNotContain "abcdefghijklmnopqrstuv"
        text shouldContain "admin"
    }

    @Test
    fun `AdminProperties toString hides the hash`() {
        val properties = AdminProperties().apply {
            username = "admin"
            passwordHash = "{bcrypt}\$2a\$12\$abcdefghijklmnopqrstuv"
        }
        properties.toString() shouldNotContain "abcdefghijklmnopqrstuv"
        properties.toString() shouldNotContain "bcrypt"
    }

    @Test
    fun `roles are exactly the two documented ones`() {
        AdminRole.entries.map { it.name } shouldBe listOf("CATALOG_ADMIN", "PRICING_APPROVER")
    }
}
