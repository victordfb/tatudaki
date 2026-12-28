package com.tatudaki.store.integration.domain

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import java.util.UUID
import org.junit.jupiter.api.Test

class NewIntegrationEventTest {
    private val id = UUID.fromString("00000000-0000-0000-0000-000000000001")

    private fun event(
        topic: String = "tatudaki.purchase-requests",
        key: String = "order-1",
        type: String = "tatudaki.contracts.v1.PurchaseRequested",
        payload: ByteArray = byteArrayOf(1, 2, 3),
    ) = NewIntegrationEvent(id, topic, key, type, payload)

    @Test
    fun `a valid event is created`() {
        val created = event()
        created.eventId shouldBe id
        created.payload.toList() shouldBe listOf<Byte>(1, 2, 3)
    }

    @Test
    fun `blank topic is rejected`() {
        shouldThrow<IllegalArgumentException> { event(topic = "") }
        shouldThrow<IllegalArgumentException> { event(topic = "   ") }
    }

    @Test
    fun `blank key is rejected`() {
        shouldThrow<IllegalArgumentException> { event(key = "") }
        shouldThrow<IllegalArgumentException> { event(key = " \t") }
    }

    @Test
    fun `blank type is rejected`() {
        shouldThrow<IllegalArgumentException> { event(type = "") }
        shouldThrow<IllegalArgumentException> { event(type = "  ") }
    }

    @Test
    fun `empty payload is rejected`() {
        shouldThrow<IllegalArgumentException> { event(payload = ByteArray(0)) }
    }

    @Test
    fun `a single zero byte payload is accepted`() {
        event(payload = byteArrayOf(0)).payload.size shouldBe 1
    }

    @Test
    fun `events with equal content are equal and share a hash code`() {
        val a = event(payload = byteArrayOf(0, 1, 2))
        val b = event(payload = byteArrayOf(0, 1, 2))
        a shouldBe b
        a.hashCode() shouldBe b.hashCode()
    }

    @Test
    fun `events differing in any field are not equal`() {
        val base = event()
        base shouldNotBe event(payload = byteArrayOf(1, 2, 4))
        base shouldNotBe event(topic = "other")
        base shouldNotBe event(key = "other")
        base shouldNotBe event(type = "other")
        base shouldNotBe NewIntegrationEvent(UUID.randomUUID(), base.topic, base.key, base.type, base.payload)
        (base.equals("not an event")) shouldBe false
    }

    @Test
    fun `toString does not dump the payload`() {
        event(payload = byteArrayOf(9, 9, 9)).toString().contains("[B@") shouldBe false
    }
}
