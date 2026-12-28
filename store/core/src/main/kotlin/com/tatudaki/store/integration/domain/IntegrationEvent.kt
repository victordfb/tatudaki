package com.tatudaki.store.integration.domain

import java.time.Instant
import java.util.UUID

class IntegrationEvent(
    val sequence: Long,
    val eventId: UUID,
    val topic: String,
    val key: String,
    val type: String,
    val payload: ByteArray,
    val createdAt: Instant,
    val confirmedAt: Instant?,
) {
    override fun equals(other: Any?): Boolean = other is IntegrationEvent &&
        sequence == other.sequence && eventId == other.eventId && topic == other.topic &&
        key == other.key && type == other.type && payload.contentEquals(other.payload) &&
        createdAt == other.createdAt && confirmedAt == other.confirmedAt

    override fun hashCode(): Int = 31 * sequence.hashCode() + eventId.hashCode()

    override fun toString() = "IntegrationEvent(sequence=$sequence, eventId=$eventId, topic=$topic, type=$type)"
}
