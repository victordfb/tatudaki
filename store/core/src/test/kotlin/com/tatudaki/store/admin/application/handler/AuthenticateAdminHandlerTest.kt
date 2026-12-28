package com.tatudaki.store.admin.application.handler

import arrow.core.Either
import com.tatudaki.store.admin.application.command.ADMIN_INVALID_MESSAGE
import com.tatudaki.store.admin.application.command.ADMIN_LOCKED_MESSAGE
import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import com.tatudaki.store.admin.application.command.AuthenticatedAdmin
import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.domain.LoginPolicy
import com.tatudaki.store.admin.support.FixedAccountProvider
import com.tatudaki.store.admin.support.InMemoryAuditLog
import com.tatudaki.store.admin.support.RecordingVerifier
import com.tatudaki.store.admin.support.adminAccount
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.infrastructure.FakeClock
import com.tatudaki.store.support.runSuspend
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldNotContain
import java.time.Duration
import java.time.Instant
import org.junit.jupiter.api.Test

class AuthenticateAdminHandlerTest {
    private val start = Instant.parse("2026-05-01T12:00:00Z")
    private val clock = FakeClock(start)
    private val audit = InMemoryAuditLog()
    private val verifier = RecordingVerifier()
    private val account = adminAccount()

    private fun handler(
        provided: com.tatudaki.store.admin.domain.AdminAccount? = account,
        policy: LoginPolicy = LoginPolicy(),
    ) = AuthenticateAdminHandler(FixedAccountProvider(provided), verifier, audit, audit, policy, clock)

    private fun login(
        username: String = "admin",
        password: String = "correct-horse",
        h: AuthenticateAdminHandler = handler(),
    ): Either<AppError, AuthenticatedAdmin> = runSuspend { h.handle(AuthenticateAdminCommand(username, password)) }

    private fun outcomes() = audit.entries.map { it.outcome }

    private fun failTimes(n: Int, h: AuthenticateAdminHandler = handler()) = repeat(n) { login(password = "wrong", h = h) }

    @Test
    fun `correct credentials return the admin with both roles and record a SUCCESS`() {
        val result = login()
        result.getOrNull() shouldBe AuthenticatedAdmin("admin", setOf("CATALOG_ADMIN", "PRICING_APPROVER"))
        val entry = audit.entries.single()
        entry.action shouldBe "admin.login"
        entry.actor shouldBe "admin"
        entry.outcome shouldBe AuditOutcome.SUCCESS
        entry.occurredAt shouldBe start
        verifier.dummyCalls shouldBe 0
    }

    @Test
    fun `wrong password for the real username records FAILURE with actor admin`() {
        login(password = "wrong") shouldBe Either.Left(AppError.Invalid(ADMIN_INVALID_MESSAGE))
        val entry = audit.entries.single()
        entry.actor shouldBe "admin"
        entry.outcome shouldBe AuditOutcome.FAILURE
        verifier.matchCalls.size shouldBe 1
        verifier.dummyCalls shouldBe 0
    }

    @Test
    fun `unknown and known usernames get the very same error value`() {
        val unknown = login(username = "nobody", password = "wrong")
        val known = login(password = "wrong")
        unknown shouldBe known
    }

    @Test
    fun `unknown username stores actor anonymous and nothing of the input`() {
        login(username = "Hunter2", password = "pw-typed-in-username-field")
        val entry = audit.entries.single()
        entry.actor shouldBe "anonymous"
        entry.subjectId shouldBe null
        entry.outcome shouldBe AuditOutcome.FAILURE
        entry.toString() shouldNotContain "Hunter2"
        entry.toString() shouldNotContain "pw-typed-in-username-field"
    }

    @Test
    fun `unknown username performs exactly one dummy verification and no real match`() {
        login(username = "nobody", password = "x")
        verifier.dummyCalls shouldBe 1
        verifier.matchCalls.shouldBeEmpty()
    }

    @Test
    fun `missing account configuration still performs the dummy verification and fails like a wrong password`() {
        val result = login(h = handler(provided = null))
        result shouldBe Either.Left(AppError.Invalid(ADMIN_INVALID_MESSAGE))
        verifier.dummyCalls shouldBe 1
        verifier.matchCalls.shouldBeEmpty()
        audit.entries.single().actor shouldBe "anonymous"
    }

    @Test
    fun `no audit entry carries the submitted password`() {
        login(password = "S3cret-Value!")
        login(username = "Hunter2", password = "Other-Secret!")
        audit.entries.toString() shouldNotContain "S3cret-Value!"
        audit.entries.toString() shouldNotContain "Other-Secret!"
        audit.entries.forEach { it.before shouldBe null; it.after shouldBe null }
    }

    @Test
    fun `four failures then the correct password succeeds`() {
        val h = handler()
        failTimes(4, h)
        login(h = h).isRight() shouldBe true
    }

    @Test
    fun `five failures lock out even the correct password with DENIED and no verification`() {
        val h = handler()
        failTimes(5, h)
        val calls = verifier.matchCalls.size
        val result = login(h = h)
        result shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
        verifier.matchCalls.size shouldBe calls
        outcomes().last() shouldBe AuditOutcome.DENIED
        audit.entries.last().actor shouldBe "admin"
    }

    @Test
    fun `a locked attempt by an unknown username is DENIED as anonymous`() {
        val h = handler()
        failTimes(5, h)
        login(username = "nobody", h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
        audit.entries.last().actor shouldBe "anonymous"
        audit.entries.last().outcome shouldBe AuditOutcome.DENIED
    }

    @Test
    fun `a locked attempt does not add a FAILURE`() {
        val h = handler()
        failTimes(5, h)
        repeat(3) { login(h = h) }
        outcomes().count { it == AuditOutcome.FAILURE } shouldBe 5
        outcomes().count { it == AuditOutcome.DENIED } shouldBe 3
    }

    @Test
    fun `the lock ends exactly when the oldest counted failure is fifteen minutes old`() {
        val h = handler()
        failTimes(5, h)
        clock.advance(Duration.ofMinutes(15).minusMillis(1))
        login(h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
        clock.advance(Duration.ofMillis(1))
        login(h = h).isRight() shouldBe true
    }

    @Test
    fun `failures spread over time slide out of the window one by one`() {
        val h = handler()
        repeat(5) {
            login(password = "wrong", h = h)
            clock.advance(Duration.ofMinutes(1))
        }
        login(h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
        clock.advance(Duration.ofMinutes(10).minusMillis(1))
        login(h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
        clock.advance(Duration.ofMillis(1))
        login(h = h).isRight() shouldBe true
    }

    @Test
    fun `denied attempts do not extend the lock`() {
        val h = handler()
        failTimes(5, h)
        clock.advance(Duration.ofMinutes(10))
        login(h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
        clock.advance(Duration.ofMinutes(5))
        login(h = h).isRight() shouldBe true
    }

    @Test
    fun `a success resets the counter`() {
        val h = handler()
        failTimes(4, h)
        login(h = h).isRight() shouldBe true
        failTimes(4, h)
        login(h = h).isRight() shouldBe true
    }

    @Test
    fun `five failures after a success lock again but four old ones do not count`() {
        val h = handler()
        failTimes(4, h)
        login(h = h)
        failTimes(5, h)
        login(h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
    }

    @Test
    fun `lockout limits are configurable`() {
        val h = handler(policy = LoginPolicy(maxFailures = 2, window = Duration.ofMinutes(1)))
        failTimes(2, h)
        login(h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
        clock.advance(Duration.ofMinutes(1))
        login(h = h).isRight() shouldBe true
    }

    @Test
    fun `a password over 72 bytes is a failure without calling matches`() {
        login(password = "a".repeat(73)) shouldBe Either.Left(AppError.Invalid(ADMIN_INVALID_MESSAGE))
        verifier.matchCalls.shouldBeEmpty()
        audit.entries.single().outcome shouldBe AuditOutcome.FAILURE
    }

    @Test
    fun `a password of exactly 72 bytes is verified`() {
        val password = "a".repeat(72)
        login(password = password, h = handler(adminAccount(password = password))).isRight() shouldBe true
    }

    @Test
    fun `the limit is in bytes not characters`() {
        login(password = "é".repeat(37)).isLeft() shouldBe true
        verifier.matchCalls.shouldBeEmpty()
        val ok = "é".repeat(36)
        login(password = ok, h = handler(adminAccount(password = ok))).isRight() shouldBe true
    }

    @Test
    fun `an empty password is a failure without calling matches`() {
        login(password = "") shouldBe Either.Left(AppError.Invalid(ADMIN_INVALID_MESSAGE))
        verifier.matchCalls.shouldBeEmpty()
        audit.entries.single().outcome shouldBe AuditOutcome.FAILURE
    }

    @Test
    fun `a valid username with an over 72 byte password still runs one dummy verification`() {
        val result = login(password = "a".repeat(80))
        result shouldBe Either.Left(AppError.Invalid(ADMIN_INVALID_MESSAGE))
        verifier.dummyCalls shouldBe 1
        verifier.matchCalls.shouldBeEmpty()
        audit.entries.single().outcome shouldBe AuditOutcome.FAILURE
        audit.entries.single().actor shouldBe "admin"
    }

    @Test
    fun `a valid username with an empty password still runs one dummy verification`() {
        val result = login(password = "")
        result shouldBe Either.Left(AppError.Invalid(ADMIN_INVALID_MESSAGE))
        verifier.dummyCalls shouldBe 1
        verifier.matchCalls.shouldBeEmpty()
        audit.entries.single().outcome shouldBe AuditOutcome.FAILURE
    }

    @Test
    fun `degenerate passwords give the same error value as a wrong password and as an unknown user`() {
        val wrong = login(password = "wrong")
        login(password = "") shouldBe wrong
        login(password = "a".repeat(80)) shouldBe wrong
        login(username = "nobody", password = "x") shouldBe wrong
    }

    @Test
    fun `every failed path performs exactly one password work unit`() {
        login(password = "wrong")
        login(password = "")
        login(password = "a".repeat(80))
        login(username = "nobody", password = "x")
        (verifier.matchCalls.size + verifier.dummyCalls) shouldBe 4
    }

    @Test
    fun `blank username is a failure audited as anonymous`() {
        login(username = "", password = "x") shouldBe Either.Left(AppError.Invalid(ADMIN_INVALID_MESSAGE))
        audit.entries.single().actor shouldBe "anonymous"
    }

    @Test
    fun `oversized and empty passwords count toward the lockout`() {
        val h = handler()
        repeat(3) { login(password = "", h = h) }
        repeat(2) { login(password = "a".repeat(100), h = h) }
        login(h = h) shouldBe Either.Left(AppError.Invalid(ADMIN_LOCKED_MESSAGE))
    }

    @Test
    fun `a failing audit insert fails closed and never returns a success`() {
        audit.failOnRecord = IllegalStateException("db down")
        shouldThrow<IllegalStateException> { login() }
    }

    @Test
    fun `timestamps come from the clock`() {
        clock.advance(Duration.ofSeconds(90))
        login(password = "wrong")
        audit.entries.single().occurredAt shouldBe start.plusSeconds(90)
    }
}
