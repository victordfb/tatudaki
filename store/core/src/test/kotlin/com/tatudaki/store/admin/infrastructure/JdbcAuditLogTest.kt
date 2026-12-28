package com.tatudaki.store.admin.infrastructure

import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditLog
import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.support.CoreTestApplication
import com.tatudaki.store.support.PostgresIntegrationTest
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import java.time.Instant
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.dao.DataAccessException
import org.springframework.jdbc.core.JdbcTemplate
import org.springframework.transaction.IllegalTransactionStateException
import org.springframework.transaction.support.TransactionTemplate

@SpringBootTest(
    classes = [CoreTestApplication::class],
    properties = ["spring.jpa.open-in-view=false", "spring.flyway.enabled=true", "qa.context=audit-log"],
)
class JdbcAuditLogTest : PostgresIntegrationTest() {
    @Autowired lateinit var recorder: AuditRecorder

    @Autowired lateinit var log: AuditLog

    @Autowired lateinit var tx: TransactionTemplate

    @Autowired lateinit var jdbc: JdbcTemplate

    private val t0 = Instant.parse("2026-05-01T12:00:00Z")

    @BeforeEach
    fun clean() {
        jdbc.execute("alter table audit_event disable trigger audit_event_no_truncate")
        jdbc.execute("truncate audit_event restart identity")
        jdbc.execute("alter table audit_event enable trigger audit_event_no_truncate")
    }

    private fun entry(
        at: Instant = t0,
        action: String = "admin.login",
        actor: String = "admin",
        outcome: AuditOutcome = AuditOutcome.SUCCESS,
        before: Map<String, Any?>? = null,
        after: Map<String, Any?>? = null,
    ) = AuditEntry(at, actor, action, "admin_session", "admin", outcome, before, after, "why")

    private fun record(vararg entries: AuditEntry) = tx.executeWithoutResult { entries.forEach(recorder::record) }

    private fun count() = jdbc.queryForObject("select count(*) from audit_event", Int::class.java)

    @Test
    fun `an entry recorded inside a transaction persists with every field`() {
        record(entry(before = mapOf("name" to "a", "n" to 1), after = mapOf("name" to "b", "n" to null)))
        val row = log.latest(10).single()
        row.actor shouldBe "admin"
        row.action shouldBe "admin.login"
        row.subjectType shouldBe "admin_session"
        row.subjectId shouldBe "admin"
        row.outcome shouldBe AuditOutcome.SUCCESS
        row.reason shouldBe "why"
        row.occurredAt shouldBe t0
        row.beforeJson!! shouldContain "\"name\""
        row.beforeJson!! shouldContain "\"a\""
        row.afterJson!! shouldContain "\"b\""
    }

    @Test
    fun `null states and nullable fields are stored as null`() {
        record(AuditEntry(t0, "admin", "a.b", "thing"))
        val row = log.latest(1).single()
        row.beforeJson shouldBe null
        row.afterJson shouldBe null
        row.subjectId shouldBe null
        row.reason shouldBe null
    }

    @Test
    fun `json with quotes and markup is stored and returned verbatim`() {
        record(entry(after = mapOf("html" to "<script>alert(\"x\")</script>")))
        log.latest(1).single().afterJson!! shouldContain "<script>"
    }

    @Test
    fun `occurred_at is stored as timestamptz at UTC`() {
        record(entry(at = Instant.parse("2026-05-01T23:30:00.123456Z")))
        jdbc.queryForObject(
            "select to_char(occurred_at at time zone 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.US') from audit_event",
            String::class.java,
        ) shouldBe "2026-05-01T23:30:00.123456"
        log.latest(1).single().occurredAt shouldBe Instant.parse("2026-05-01T23:30:00.123456Z")
    }

    @Test
    fun `record without a transaction fails and persists nothing`() {
        shouldThrow<IllegalTransactionStateException> { recorder.record(entry()) }
        count() shouldBe 0
    }

    @Test
    fun `a rollback discards the entry`() {
        tx.executeWithoutResult { status ->
            recorder.record(entry())
            status.setRollbackOnly()
        }
        count() shouldBe 0
    }

    @Test
    fun `latest returns newest first and applies the limit`() {
        record(entry(at = t0.plusSeconds(10), action = "a.two"), entry(at = t0, action = "a.one"))
        record(entry(at = t0.plusSeconds(20), action = "a.three"))
        log.latest(10).map { it.action } shouldBe listOf("a.three", "a.two", "a.one")
        log.latest(2).map { it.action } shouldBe listOf("a.three", "a.two")
        log.latest(1).map { it.action } shouldBe listOf("a.three")
    }

    @Test
    fun `entries with the same instant are ordered by insertion newest first`() {
        record(entry(action = "first"), entry(action = "second"))
        log.latest(10).map { it.action } shouldBe listOf("second", "first")
    }

    @Test
    fun `loginAttemptsAfter only returns admin login events strictly after the instant`() {
        record(
            entry(at = t0, outcome = AuditOutcome.FAILURE),
            entry(at = t0.plusSeconds(1), outcome = AuditOutcome.FAILURE),
            entry(at = t0.plusSeconds(2), outcome = AuditOutcome.DENIED),
            entry(at = t0.plusSeconds(3), action = "admin.logout"),
            entry(at = t0.plusSeconds(4), outcome = AuditOutcome.SUCCESS),
        )
        val attempts = log.loginAttemptsAfter(t0)
        attempts.map { it.outcome } shouldBe listOf(AuditOutcome.FAILURE, AuditOutcome.SUCCESS)
        attempts.map { it.occurredAt } shouldBe listOf(t0.plusSeconds(1), t0.plusSeconds(4))
        log.loginAttemptsAfter(t0.plusSeconds(10)).shouldBeEmpty()
    }

    @Test
    fun `DENIED rows never reach the lockout query however many are inserted`() {
        record(entry(at = t0.plusSeconds(1), outcome = AuditOutcome.FAILURE))
        repeat(50) { i -> record(entry(at = t0.plusSeconds(2L + i), outcome = AuditOutcome.DENIED)) }
        val attempts = log.loginAttemptsAfter(t0)
        attempts.map { it.outcome } shouldBe listOf(AuditOutcome.FAILURE)
        count() shouldBe 51
    }

    @Test
    fun `loginAttemptsAfter returns rows in chronological order`() {
        record(
            entry(at = t0.plusSeconds(5), outcome = AuditOutcome.SUCCESS),
            entry(at = t0.plusSeconds(1), outcome = AuditOutcome.FAILURE),
            entry(at = t0.plusSeconds(3), outcome = AuditOutcome.FAILURE),
        )
        log.loginAttemptsAfter(t0).map { it.occurredAt } shouldBe
            listOf(t0.plusSeconds(1), t0.plusSeconds(3), t0.plusSeconds(5))
    }

    @Test
    fun `loginAttemptsAfter takes the transaction scoped advisory lock and works in an open transaction`() {
        val locked = tx.execute {
            log.loginAttemptsAfter(t0)
            jdbc.queryForObject(
                "select count(*) from pg_locks where locktype = 'advisory' and pid = pg_backend_pid()",
                Int::class.java,
            )
        }
        (locked!! >= 1) shouldBe true
        jdbc.queryForObject(
            "select count(*) from pg_locks where locktype = 'advisory' and pid = pg_backend_pid()",
            Int::class.java,
        ) shouldBe 0
    }

    @Test
    fun `the schema rejects an unknown outcome and blank text columns`() {
        shouldThrow<DataAccessException> {
            jdbc.update(
                "insert into audit_event (occurred_at, actor, action, subject_type, outcome) values (now(), 'a', 'b', 'c', 'MAYBE')",
            )
        }
        shouldThrow<DataAccessException> {
            jdbc.update("insert into audit_event (occurred_at, actor, action, subject_type, outcome) values (now(), '', 'b', 'c', 'SUCCESS')")
        }
        shouldThrow<DataAccessException> {
            jdbc.update("insert into audit_event (occurred_at, actor, action, subject_type, outcome) values (now(), 'a', '', 'c', 'SUCCESS')")
        }
        shouldThrow<DataAccessException> {
            jdbc.update("insert into audit_event (occurred_at, actor, action, subject_type, outcome) values (now(), 'a', 'b', '', 'SUCCESS')")
        }
    }

    @Test
    fun `UPDATE DELETE and TRUNCATE are rejected by the append-only trigger`() {
        record(entry())
        shouldThrow<DataAccessException> { jdbc.update("update audit_event set actor = 'evil'") }
            .message!! shouldContain "append-only"
        shouldThrow<DataAccessException> { jdbc.update("delete from audit_event") }.message!! shouldContain "append-only"
        shouldThrow<DataAccessException> { jdbc.execute("truncate audit_event") }.message!! shouldContain "append-only"
        count() shouldBe 1
        log.latest(1).single().actor shouldBe "admin"
    }

    @Test
    fun `the application API has no update or delete path`() {
        AuditRecorder::class.java.declaredMethods.map { it.name } shouldBe listOf("record")
        AuditLog::class.java.declaredMethods.map { it.name }.sorted() shouldBe listOf("latest", "loginAttemptsAfter")
    }

    @Test
    fun `both indexes from the plan exist`() {
        val indexes = jdbc.queryForList("select indexname from pg_indexes where tablename = 'audit_event'", String::class.java)
        indexes.contains("audit_event_occurred_at_idx") shouldBe true
        indexes.contains("audit_event_action_idx") shouldBe true
    }
}
