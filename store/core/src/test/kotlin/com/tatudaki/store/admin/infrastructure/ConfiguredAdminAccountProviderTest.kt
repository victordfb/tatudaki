package com.tatudaki.store.admin.infrastructure

import ch.qos.logback.classic.Level
import ch.qos.logback.classic.Logger
import ch.qos.logback.classic.spi.ILoggingEvent
import ch.qos.logback.core.read.ListAppender
import com.tatudaki.store.admin.domain.AdminRole
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.slf4j.LoggerFactory

class ConfiguredAdminAccountProviderTest {
    private val logger = LoggerFactory.getLogger(ConfiguredAdminAccountProvider::class.java) as Logger
    private val appender = ListAppender<ILoggingEvent>()

    @BeforeEach
    fun attach() {
        appender.start()
        logger.addAppender(appender)
    }

    @AfterEach
    fun detach() {
        logger.detachAppender(appender)
        appender.stop()
    }

    private fun provider(user: String?, hash: String?) =
        ConfiguredAdminAccountProvider(AdminProperties().apply { username = user; passwordHash = hash })

    private fun warnings() = appender.list.filter { it.level == Level.WARN }

    @Test
    fun `both properties set return the account with both roles`() {
        val account = provider("admin", "{bcrypt}\$2a\$12\$x").find()!!
        account.username shouldBe "admin"
        account.passwordHash shouldBe "{bcrypt}\$2a\$12\$x"
        account.roles shouldBe setOf(AdminRole.CATALOG_ADMIN, AdminRole.PRICING_APPROVER)
        warnings().size shouldBe 0
    }

    @Test
    fun `missing blank or whitespace values return null`() {
        provider(null, null).find() shouldBe null
        provider("admin", null).find() shouldBe null
        provider(null, "h").find() shouldBe null
        provider("", "h").find() shouldBe null
        provider("admin", "").find() shouldBe null
        provider("  ", "h").find() shouldBe null
        provider("admin", "   ").find() shouldBe null
    }

    @Test
    fun `a missing configuration logs exactly one warning across many lookups and no values`() {
        val p = provider("", "{bcrypt}secrethashvalue")
        repeat(10) { p.find() }
        val warns = warnings()
        warns.size shouldBe 1
        warns.single().formattedMessage shouldNotContain "secrethashvalue"
        warns.single().argumentArray shouldBe null
    }
}
