package com.tatudaki.store.integration.infrastructure

import com.tatudaki.store.integration.domain.IntegrationEvent
import com.tatudaki.store.integration.domain.IntegrationEventRecorder
import com.tatudaki.store.integration.domain.IntegrationEventRepository
import com.tatudaki.store.integration.domain.NewIntegrationEvent
import com.tatudaki.store.sharedkernel.domain.Clock
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.util.UUID
import org.springframework.jdbc.core.simple.JdbcClient
import org.springframework.stereotype.Repository
import org.springframework.transaction.annotation.Propagation
import org.springframework.transaction.annotation.Transactional

@Repository
class JdbcIntegrationEventStore(
    private val jdbc: JdbcClient,
    private val clock: Clock,
) : IntegrationEventRecorder, IntegrationEventRepository {
    @Transactional(propagation = Propagation.MANDATORY)
    override fun record(event: NewIntegrationEvent) {
        jdbc.sql("select pg_advisory_xact_lock(:key)").param("key", LOCK_KEY).query().singleRow()
        jdbc.sql(
            """
            insert into integration_event (event_id, topic, event_key, type, payload, created_at)
            values (:eventId, :topic, :key, :type, :payload, :createdAt)
            """.trimIndent(),
        )
            .param("eventId", event.eventId)
            .param("topic", event.topic)
            .param("key", event.key)
            .param("type", event.type)
            .param("payload", event.payload)
            .param("createdAt", utc(clock.now()))
            .update()
    }

    @Transactional(readOnly = true)
    override fun findPending(limit: Int): List<IntegrationEvent> = jdbc.sql(
        """
        select sequence, event_id, topic, event_key, type, payload, created_at, confirmed_at
        from integration_event
        where confirmed_at is null
        order by sequence
        limit :limit
        """.trimIndent(),
    ).param("limit", limit).query { rs, _ ->
        IntegrationEvent(
            sequence = rs.getLong("sequence"),
            eventId = rs.getObject("event_id", UUID::class.java),
            topic = rs.getString("topic"),
            key = rs.getString("event_key"),
            type = rs.getString("type"),
            payload = rs.getBytes("payload"),
            createdAt = rs.getObject("created_at", OffsetDateTime::class.java).toInstant(),
            confirmedAt = rs.getObject("confirmed_at", OffsetDateTime::class.java)?.toInstant(),
        )
    }.list()

    @Transactional
    override fun confirm(ids: Set<UUID>, at: Instant): Int {
        if (ids.isEmpty()) return 0
        return jdbc.sql(
            "update integration_event set confirmed_at = :at where event_id in (:ids) and confirmed_at is null",
        ).param("at", utc(at)).param("ids", ids.toList()).update()
    }

    private fun utc(instant: Instant): OffsetDateTime = instant.atOffset(ZoneOffset.UTC)

    private companion object {
        const val LOCK_KEY = 7_030_001L
    }
}
