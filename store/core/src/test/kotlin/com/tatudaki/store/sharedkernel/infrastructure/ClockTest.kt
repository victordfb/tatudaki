package com.tatudaki.store.sharedkernel.infrastructure

import io.kotest.matchers.shouldBe
import java.time.Duration
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneOffset
import org.junit.jupiter.api.Test

class ClockTest {
    private fun saoPauloAt(instant: String) =
        SaoPauloClock(java.time.Clock.fixed(Instant.parse(instant), ZoneOffset.UTC))

    @Test
    fun `SaoPauloClock today uses the Sao Paulo date after UTC midnight`() {
        saoPauloAt("2026-03-01T02:30:00Z").today() shouldBe LocalDate.parse("2026-02-28")
    }

    @Test
    fun `SaoPauloClock flips the date at 03 00 UTC`() {
        saoPauloAt("2026-03-01T02:59:59Z").today() shouldBe LocalDate.parse("2026-02-28")
        saoPauloAt("2026-03-01T03:00:00Z").today() shouldBe LocalDate.parse("2026-03-01")
    }

    @Test
    fun `SaoPauloClock now returns the source instant`() {
        saoPauloAt("2026-03-01T02:30:00Z").now() shouldBe Instant.parse("2026-03-01T02:30:00Z")
    }

    @Test
    fun `SaoPauloClock zone is America Sao_Paulo`() {
        SaoPauloClock.ZONE.id shouldBe "America/Sao_Paulo"
    }

    @Test
    fun `SaoPauloClock default constructor follows the system instant`() {
        val before = Instant.now()
        val now = SaoPauloClock().now()
        val after = Instant.now()
        (now >= before && now <= after) shouldBe true
    }

    @Test
    fun `FakeClock returns the given instant`() {
        val clock = FakeClock(Instant.parse("2026-03-01T02:30:00Z"))
        clock.now() shouldBe Instant.parse("2026-03-01T02:30:00Z")
        clock.today() shouldBe LocalDate.parse("2026-02-28")
    }

    @Test
    fun `FakeClock can be advanced`() {
        val clock = FakeClock(Instant.parse("2026-03-01T02:30:00Z"))
        clock.advance(Duration.ofMinutes(30))
        clock.now() shouldBe Instant.parse("2026-03-01T03:00:00Z")
        clock.today() shouldBe LocalDate.parse("2026-03-01")
        clock.advance(Duration.ofDays(1))
        clock.now() shouldBe Instant.parse("2026-03-02T03:00:00Z")
    }
}
