package com.tatudaki.store.integration.domain

import java.util.UUID

class NewIntegrationEvent(
    val eventId: UUID,
    val topic: String,
    val key: String,
    val type: String,
    val payload: ByteArray,
) {
    init {
        require(topic.isNotBlank()) { "Event topic must not be blank" }
        require(key.isNotBlank()) { "Event key must not be blank" }
        require(type.isNotBlank()) { "Event type must not be blank" }
        require(payload.isNotEmpty()) { "Event payload must not be empty" }
    }

    override fun equals(other: Any?): Boolean = other is NewIntegrationEvent &&
        eventId == other.eventId && topic == other.topic && key == other.key &&
        type == other.type && payload.contentEquals(other.payload)

    override fun hashCode(): Int {
        var result = eventId.hashCode()
        result = 31 * result + topic.hashCode()
        result = 31 * result + key.hashCode()
        result = 31 * result + type.hashCode()
        return 31 * result + payload.contentHashCode()
    }

    override fun toString() = "NewIntegrationEvent(eventId=$eventId, topic=$topic, key=$key, type=$type)"
}
