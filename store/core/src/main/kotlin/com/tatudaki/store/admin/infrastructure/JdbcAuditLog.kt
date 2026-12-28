package com.tatudaki.store.admin.infrastructure

import com.tatudaki.store.admin.domain.AuditEntry
import com.tatudaki.store.admin.domain.AuditLog
import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.domain.AuditRecord
import com.tatudaki.store.admin.domain.AuditRecorder
import com.tatudaki.store.admin.domain.LoginAttempt
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneOffset
import org.springframework.jdbc.core.simple.JdbcClient
import org.springframework.stereotype.Repository
import org.springframework.transaction.annotation.Propagation
import org.springframework.transaction.annotation.Transactional
import tools.jackson.databind.json.JsonMapper

@Repository
class JdbcAuditLog(private val jdbc: JdbcClient) : AuditRecorder, AuditLog {
    private val json = JsonMapper.builder().build()

    @Transactional(propagation = Propagation.MANDATORY)
    override fun record(entry: AuditEntry) {
        jdbc.sql(
            """
            insert into audit_event
                (occurred_at, actor, action, subject_type, subject_id, outcome, before_state, after_state, reason)
            values
                (:occurredAt, :actor, :action, :subjectType, :subjectId, :outcome,
                 cast(:before as jsonb), cast(:after as jsonb), :reason)
            """.trimIndent(),
        )
            .param("occurredAt", utc(entry.occurredAt))
            .param("actor", entry.actor)
            .param("action", entry.action)
            .param("subjectType", entry.subjectType)
            .param("subjectId", entry.subjectId)
            .param("outcome", entry.outcome.name)
            .param("before", entry.before?.let(json::writeValueAsString))
            .param("after", entry.after?.let(json::writeValueAsString))
            .param("reason", entry.reason)
            .update()
    }

    @Transactional(readOnly = true)
    override fun latest(limit: Int): List<AuditRecord> = jdbc.sql(
        """
        select id, occurred_at, actor, action, subject_type, subject_id, outcome,
               before_state::text as before_state, after_state::text as after_state, reason
        from audit_event
        order by occurred_at desc, id desc
        limit :limit
        """.trimIndent(),
    ).param("limit", limit).query { rs, _ ->
        AuditRecord(
            id = rs.getLong("id"),
            occurredAt = rs.getObject("occurred_at", OffsetDateTime::class.java).toInstant(),
            actor = rs.getString("actor"),
            action = rs.getString("action"),
            subjectType = rs.getString("subject_type"),
            subjectId = rs.getString("subject_id"),
            outcome = AuditOutcome.valueOf(rs.getString("outcome")),
            beforeJson = rs.getString("before_state"),
            afterJson = rs.getString("after_state"),
            reason = rs.getString("reason"),
        )
    }.list()

    @Transactional
    override fun loginAttemptsAfter(after: Instant): List<LoginAttempt> {
        jdbc.sql("select pg_advisory_xact_lock(:key)").param("key", LOGIN_LOCK_KEY).query().singleRow()
        return queryLoginAttempts(after)
    }

    private fun queryLoginAttempts(after: Instant): List<LoginAttempt> = jdbc.sql(
        """
        select occurred_at, outcome
        from audit_event
        where action = 'admin.login' and outcome in ('FAILURE', 'SUCCESS') and occurred_at > :after
        order by occurred_at, id
        """.trimIndent(),
    ).param("after", utc(after)).query { rs, _ ->
        LoginAttempt(
            occurredAt = rs.getObject("occurred_at", OffsetDateTime::class.java).toInstant(),
            outcome = AuditOutcome.valueOf(rs.getString("outcome")),
        )
    }.list()

    private fun utc(instant: Instant): OffsetDateTime = instant.atOffset(ZoneOffset.UTC)

    companion object {
        // Advisory-lock key serializing admin login attempts; distinct from the integration event
        // store key (7_030_001L). Held until the handler transaction ends.
        const val LOGIN_LOCK_KEY = 4_050_001L
    }
}
