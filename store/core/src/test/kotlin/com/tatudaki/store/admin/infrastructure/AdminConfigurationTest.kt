package com.tatudaki.store.admin.infrastructure

import ch.qos.logback.classic.Level
import ch.qos.logback.classic.Logger
import ch.qos.logback.classic.spi.ILoggingEvent
import ch.qos.logback.core.read.ListAppender
import com.tatudaki.store.admin.domain.AdminAccountProvider
import com.tatudaki.store.admin.domain.LoginPolicy
import com.tatudaki.store.admin.domain.PasswordVerifier
import io.kotest.matchers.shouldBe
import java.time.Duration
import org.junit.jupiter.api.Test
import org.slf4j.LoggerFactory
import org.springframework.boot.test.context.runner.ApplicationContextRunner

class AdminConfigurationTest {
    private val runner = ApplicationContextRunner().withUserConfiguration(AdminConfiguration::class.java)

    @Test
    fun `with no admin configuration the context still starts and no account exists`() {
        runner.run { context ->
            (context.startupFailure == null) shouldBe true
            context.getBean(AdminAccountProvider::class.java).find() shouldBe null
            (context.getBean(PasswordVerifier::class.java) is BCryptPasswordVerifier) shouldBe true
        }
    }

    @Test
    fun `blank values from empty environment placeholders mean no account`() {
        runner.withPropertyValues("tatudaki.admin.username=", "tatudaki.admin.password-hash=").run { context ->
            context.getBean(AdminAccountProvider::class.java).find() shouldBe null
        }
    }

    @Test
    fun `username and hash are bound from tatudaki admin`() {
        runner.withPropertyValues("tatudaki.admin.username=boss", "tatudaki.admin.password-hash={bcrypt}abc").run { context ->
            val account = context.getBean(AdminAccountProvider::class.java).find()!!
            account.username shouldBe "boss"
            account.passwordHash shouldBe "{bcrypt}abc"
        }
    }

    @Test
    fun `lockout defaults to 5 in 15 minutes`() {
        runner.run { it.getBean(LoginPolicy::class.java) shouldBe LoginPolicy(5, Duration.ofMinutes(15)) }
    }

    @Test
    fun `lockout limits are configurable`() {
        runner.withPropertyValues("tatudaki.admin.lockout.max-failures=3", "tatudaki.admin.lockout.window=20m").run {
            it.getBean(LoginPolicy::class.java) shouldBe LoginPolicy(3, Duration.ofMinutes(20))
        }
    }

    @Test
    fun `an invalid lockout limit stops startup instead of silently disabling the lock`() {
        runner.withPropertyValues("tatudaki.admin.lockout.max-failures=0").run {
            (it.startupFailure != null) shouldBe true
        }
    }

    @Test
    fun `starting without admin configuration logs exactly one warning during startup and no values`() {
        val logger = LoggerFactory.getLogger(ConfiguredAdminAccountProvider::class.java) as Logger
        val appender = ListAppender<ILoggingEvent>().also { it.start() }
        logger.addAppender(appender)
        try {
            runner.withPropertyValues("tatudaki.admin.password-hash={bcrypt}startupsecret").run { context ->
                (context.startupFailure == null) shouldBe true
            }
        } finally {
            logger.detachAppender(appender)
        }
        val warnings = appender.list.filter { it.level == Level.WARN }
        warnings.size shouldBe 1
        warnings.single().formattedMessage.contains("startupsecret") shouldBe false
    }

    @Test
    fun `starting with a complete admin configuration logs no warning`() {
        val logger = LoggerFactory.getLogger(ConfiguredAdminAccountProvider::class.java) as Logger
        val appender = ListAppender<ILoggingEvent>().also { it.start() }
        logger.addAppender(appender)
        try {
            runner.withPropertyValues("tatudaki.admin.username=admin", "tatudaki.admin.password-hash={bcrypt}x").run { }
        } finally {
            logger.detachAppender(appender)
        }
        appender.list.filter { it.level == Level.WARN }.size shouldBe 0
    }
}
