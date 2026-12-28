package com.tatudaki.store.sharedkernel.domain

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import java.math.BigDecimal
import org.junit.jupiter.api.Test

class MoneyTest {
    @Test
    fun `of accepts exactly two decimals`() {
        Money.of("10.00").amount shouldBe BigDecimal("10.00")
    }

    @Test
    fun `of rejects three decimals`() {
        shouldThrow<IllegalArgumentException> { Money.of("10.001") }.message!! shouldContain "exactly two decimals"
    }

    @Test
    fun `of rejects one decimal and zero decimals`() {
        shouldThrow<IllegalArgumentException> { Money.of("10.0") }
        shouldThrow<IllegalArgumentException> { Money.of("10") }
    }

    @Test
    fun `constructor rejects a wrong scale`() {
        shouldThrow<IllegalArgumentException> { Money(BigDecimal("10.0")) }.message!! shouldContain "exactly two decimals"
        shouldThrow<IllegalArgumentException> { Money(BigDecimal("10.000")) }
    }

    @Test
    fun `zero and negatives are allowed`() {
        Money.of("0.00").amount shouldBe BigDecimal("0.00")
        Money.of("-5.25").amount shouldBe BigDecimal("-5.25")
        Money.ZERO shouldBe Money.of("0.00")
    }

    @Test
    fun `very large values are allowed`() {
        Money.of("999999999999999999999.99").toString() shouldBe "999999999999999999999.99"
    }

    @Test
    fun `plus minus and times keep scale two`() {
        (Money.of("0.10") + Money.of("0.20")) shouldBe Money.of("0.30")
        (Money.of("10.00") - Money.of("0.01")) shouldBe Money.of("9.99")
        (Money.of("3.33") * 3) shouldBe Money.of("9.99")
        (Money.of("3.33") * 0) shouldBe Money.of("0.00")
        (Money.of("3.33") * -2) shouldBe Money.of("-6.66")
        (Money.of("1.00") - Money.of("2.50")).amount.scale() shouldBe 2
        (Money.of("1.10") * 7).amount.scale() shouldBe 2
    }

    @Test
    fun `roundedHalfUp rounds half up to two decimals`() {
        Money.roundedHalfUp(BigDecimal("10.005")) shouldBe Money.of("10.01")
        Money.roundedHalfUp(BigDecimal("10.004")) shouldBe Money.of("10.00")
        Money.roundedHalfUp(BigDecimal("2.675")) shouldBe Money.of("2.68")
        Money.roundedHalfUp(BigDecimal("-10.005")) shouldBe Money.of("-10.01")
    }

    @Test
    fun `roundedHalfUp normalizes any scale to two decimals`() {
        Money.roundedHalfUp(BigDecimal("10")).toString() shouldBe "10.00"
        Money.roundedHalfUp(BigDecimal("10.00500")) shouldBe Money.of("10.01")
        Money.roundedHalfUp(BigDecimal("10.1")).amount.scale() shouldBe 2
    }

    @Test
    fun `equality is by value and hashCode is consistent`() {
        (Money.of("10.00") == Money.of("10.00")) shouldBe true
        (Money.of("10.00") == Money.of("10.01")) shouldBe false
        Money.of("10.00").hashCode() shouldBe Money.of("10.00").hashCode()
        setOf(Money.of("1.00"), Money.of("1.00")).size shouldBe 1
    }

    @Test
    fun `toString prints two decimals without scientific notation`() {
        Money.of("10.00").toString() shouldBe "10.00"
        Money.of("0.00").toString() shouldBe "0.00"
        Money.of("-0.50").toString() shouldBe "-0.50"
    }

    @Test
    fun `compareTo orders by amount`() {
        (Money.of("1.00") < Money.of("2.00")) shouldBe true
        (Money.of("2.00") > Money.of("-2.00")) shouldBe true
        Money.of("1.00").compareTo(Money.of("1.00")) shouldBe 0
    }

    @Test
    fun `currency is BRL`() {
        Money.CURRENCY shouldBe "BRL"
    }

    @Test
    fun `no Double or Float entry point exists`() {
        val floating = setOf(
            Double::class.javaPrimitiveType,
            Float::class.javaPrimitiveType,
            Double::class.javaObjectType,
            Float::class.javaObjectType,
        )
        val parameterTypes = Money::class.java.constructors.flatMap { it.parameterTypes.toList() } +
            Money.Companion::class.java.declaredMethods.flatMap { it.parameterTypes.toList() }
        parameterTypes.filter { it in floating }.shouldBeEmpty()
    }
}
