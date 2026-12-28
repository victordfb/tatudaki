package com.tatudaki.store.bff.web.format

import com.tatudaki.store.sharedkernel.domain.Money
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldNotContain
import java.time.Instant
import java.time.LocalDate
import java.util.Locale
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test

class PtBrFormatterTest {
    private val formatter = PtBrFormatter()
    private lateinit var previous: Locale

    @BeforeEach
    fun useUsLocale() {
        previous = Locale.getDefault()
        Locale.setDefault(Locale.US)
    }

    @AfterEach
    fun restoreLocale() = Locale.setDefault(previous)

    @Test
    fun `money uses dot grouping and comma decimals`() {
        formatter.money(Money.of("9499.00")) shouldBe "R$ 9.499,00"
        formatter.money(Money.of("1234567.89")) shouldBe "R$ 1.234.567,89"
    }

    @Test
    fun `zero and small amounts`() {
        formatter.money(Money.ZERO) shouldBe "R$ 0,00"
        formatter.money(Money.of("0.05")) shouldBe "R$ 0,05"
        formatter.money(Money.of("999.99")) shouldBe "R$ 999,99"
        formatter.money(Money.of("1000.00")) shouldBe "R$ 1.000,00"
    }

    @Test
    fun `negative money puts the sign before the currency`() {
        formatter.money(Money.of("-10.00")) shouldBe "-R$ 10,00"
        formatter.money(Money.of("-1234.50")) shouldBe "-R$ 1.234,50"
    }

    @Test
    fun `local date is dd MM yyyy`() {
        formatter.date(LocalDate.of(2026, 12, 8)) shouldBe "08/12/2026"
    }

    @Test
    fun `instants are shown in Sao Paulo time`() {
        formatter.date(Instant.parse("2026-12-28T02:30:00Z")) shouldBe "27/12/2026"
        formatter.date(Instant.parse("2026-12-28T03:00:00Z")) shouldBe "28/12/2026"
    }

    @Test
    fun `date time adds hours and minutes`() {
        formatter.dateTime(Instant.parse("2026-12-28T02:30:00Z")) shouldBe "27/12/2026 23:30"
    }

    @Test
    fun `null renders an em dash and never throws`() {
        formatter.money(null) shouldBe "—"
        formatter.date(null as LocalDate?) shouldBe "—"
        formatter.date(null as Instant?) shouldBe "—"
        formatter.dateTime(null) shouldBe "—"
    }

    @Test
    fun `output has no non breaking space and ignores the default locale`() {
        val outputs = listOf(
            formatter.money(Money.of("9499.00")),
            formatter.money(Money.of("-1234567.89")),
            formatter.date(LocalDate.of(2026, 12, 8)),
            formatter.dateTime(Instant.parse("2026-12-28T02:30:00Z")),
        )
        outputs.forEach {
            it shouldNotContain "\u00A0"
            it shouldNotContain "\u202F"
        }
        Locale.setDefault(Locale.GERMANY)
        formatter.money(Money.of("9499.00")) shouldBe "R$ 9.499,00"
        Locale.setDefault(Locale.forLanguageTag("ar-EG"))
        formatter.money(Money.of("9499.00")) shouldBe "R$ 9.499,00"
        formatter.date(LocalDate.of(2026, 12, 8)) shouldBe "08/12/2026"
    }
}
