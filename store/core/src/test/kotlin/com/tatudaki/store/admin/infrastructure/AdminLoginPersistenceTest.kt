package com.tatudaki.store.admin.infrastructure

import com.tatudaki.store.admin.application.command.ADMIN_INVALID_MESSAGE
import com.tatudaki.store.admin.application.command.ADMIN_LOCKED_MESSAGE
import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import com.tatudaki.store.admin.application.command.RecordAdminLogoutCommand
import com.tatudaki.store.admin.application.query.ListAuditEntriesQuery
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.infrastructure.FakeClock
import com.tatudaki.store.sharedkernel.domain.Clock
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import com.tatudaki.store.support.runSuspend
import com.trendyol.kediatr.Mediator
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldNotContain
import java.time.Duration
import java.time.Instant
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.context.TestConfiguration
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Import
import org.springframework.context.annotation.Primary
import org.springframework.jdbc.core.JdbcTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = [
        "spring.jpa.open-in-view=false",
        "spring.flyway.enabled=true",
        "qa.context=admin-login",
        "tatudaki.admin.username=admin",
    ],
)
@Import(AdminLoginPersistenceTest.FixedClock::class)
class AdminLoginPersistenceTest : PostgresIntegrationTest() {
    @TestConfiguration
    class FixedClock {
        @Bean
        @Primary
        fun testClock(): Clock = CLOCK
    }

    @Autowired lateinit var mediator: Mediator

    @Autowired lateinit var jdbc: JdbcTemplate

    @Autowired lateinit var properties: AdminProperties

    @BeforeEach
    fun prepare() {
        properties.passwordHash = BCryptHasher.hash("correct-horse")
        CLOCK.reset()
        jdbc.execute("alter table audit_event disable trigger audit_event_no_truncate")
        jdbc.execute("truncate audit_event restart identity")
        jdbc.execute("alter table audit_event enable trigger audit_event_no_truncate")
    }

    private fun login(user: String = "admin", password: String = "correct-horse") =
        runSuspend { mediator.send(AuthenticateAdminCommand(user, password)) }

    private fun rows() = jdbc.queryForList("select actor, action, outcome from audit_event order by id")

    @Test
    fun `success writes an admin login SUCCESS row`() {
        login().isRight() shouldBe true
        rows().single() shouldBe mapOf("actor" to "admin", "action" to "admin.login", "outcome" to "SUCCESS")
    }

    @Test
    fun `failure rows keep actor admin for the real user and anonymous otherwise`() {
        login(password = "bad").leftOrNull() shouldBe AppError.Invalid(ADMIN_INVALID_MESSAGE)
        login(user = "Hunter2", password = "bad").leftOrNull() shouldBe AppError.Invalid(ADMIN_INVALID_MESSAGE)
        rows().map { it["actor"] } shouldBe listOf("admin", "anonymous")
        jdbc.queryForObject("select count(*) from audit_event where actor = 'Hunter2'", Int::class.java) shouldBe 0
    }

    @Test
    fun `lockout is derived from the table, DENIED is stored and the lock ends after the window`() {
        repeat(5) { login(password = "bad") }
        login().leftOrNull() shouldBe AppError.Invalid(ADMIN_LOCKED_MESSAGE)
        rows().last()["outcome"] shouldBe "DENIED"
        jdbc.queryForObject("select count(*) from audit_event where outcome = 'FAILURE'", Int::class.java) shouldBe 5
        CLOCK.advance(Duration.ofMinutes(15))
        login().isRight() shouldBe true
    }

    @Test
    fun `parallel wrong logins leave at most five FAILURE rows and the rest are DENIED`() {
        val attempts = 16
        val pool = java.util.concurrent.Executors.newFixedThreadPool(attempts)
        val start = java.util.concurrent.CountDownLatch(1)
        try {
            val futures = (1..attempts).map {
                pool.submit<Any?> {
                    start.await()
                    login(password = "bad").leftOrNull()
                }
            }
            start.countDown()
            val errors = futures.map { it.get(60, java.util.concurrent.TimeUnit.SECONDS) }
            errors.count { it == AppError.Invalid(ADMIN_INVALID_MESSAGE) } shouldBe 5
            errors.count { it == AppError.Invalid(ADMIN_LOCKED_MESSAGE) } shouldBe attempts - 5
        } finally {
            pool.shutdownNow()
        }
        jdbc.queryForObject("select count(*) from audit_event where outcome = 'FAILURE'", Int::class.java) shouldBe 5
        jdbc.queryForObject("select count(*) from audit_event where outcome = 'DENIED'", Int::class.java) shouldBe attempts - 5
    }

    @Test
    fun `no row of the table holds the submitted password or the hash`() {
        login(password = "Pa55-never-stored")
        login(user = "Pa55-never-stored", password = "Pa55-never-stored")
        val dump = jdbc.queryForList("select * from audit_event").toString()
        dump shouldNotContain "Pa55-never-stored"
        dump shouldNotContain properties.passwordHash!!
        dump shouldNotContain "correct-horse"
    }

    @Test
    fun `logout is recorded and the list query returns newest first`() {
        login()
        CLOCK.advance(Duration.ofMinutes(1))
        runSuspend { mediator.send(RecordAdminLogoutCommand("admin")) }.isRight() shouldBe true
        val views = runSuspend { mediator.send(ListAuditEntriesQuery()) }.getOrNull()!!
        views.map { it.action } shouldBe listOf("admin.logout", "admin.login")
        views.first().subject shouldBe "admin_session:admin"
    }

    @Test
    fun `an invalid list limit is Invalid through the mediator`() {
        (runSuspend { mediator.send(ListAuditEntriesQuery(0)) }.leftOrNull() is AppError.Invalid) shouldBe true
        (runSuspend { mediator.send(ListAuditEntriesQuery(201)) }.leftOrNull() is AppError.Invalid) shouldBe true
    }

    companion object {
        private val START: Instant = Instant.parse("2026-05-01T12:00:00Z")
        val CLOCK = ResettableClock(START)
    }

    class ResettableClock(private val start: Instant) : Clock {
        private val delegate = AtomicClock(start)

        override fun now(): Instant = delegate.now()

        override fun today() = FakeClock(delegate.now()).today()

        fun advance(duration: Duration) = delegate.advance(duration)

        fun reset() = delegate.reset(start)
    }

    class AtomicClock(initial: Instant) {
        @Volatile private var current: Instant = initial

        fun now(): Instant = current

        fun advance(duration: Duration) {
            current = current.plus(duration)
        }

        fun reset(to: Instant) {
            current = to
        }
    }
}
