package com.tatudaki.store.bff.web.format

import com.tatudaki.store.sharedkernel.domain.Money
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import java.time.Instant
import java.time.LocalDate
import org.junit.jupiter.api.Test

class PtBrFormatTest {
    private val format = PtBrFormat()

    @Test
    fun `delegates money`() {
        format.money(Money.of("9499.00")) shouldBe "R$ 9.499,00"
        format.money(null) shouldBe "—"
    }

    @Test
    fun `date accepts local dates and instants`() {
        format.date(LocalDate.of(2026, 12, 8)) shouldBe "08/12/2026"
        format.date(Instant.parse("2026-12-28T02:30:00Z")) shouldBe "27/12/2026"
        format.date(null) shouldBe "—"
    }

    @Test
    fun `date rejects other types`() {
        shouldThrow<IllegalArgumentException> { format.date("2026-12-08") }
    }

    @Test
    fun `date time delegates`() {
        format.dateTime(Instant.parse("2026-12-28T02:30:00Z")) shouldBe "27/12/2026 23:30"
        format.dateTime(null) shouldBe "—"
    }
}
