package com.tatudaki.store.sharedkernel.domain

import java.math.BigDecimal
import java.math.RoundingMode

class Money(val amount: BigDecimal) : Comparable<Money> {
    init {
        require(amount.scale() == SCALE) { "Money must have exactly two decimals, got $amount" }
    }

    operator fun plus(other: Money) = Money(amount.add(other.amount))

    operator fun minus(other: Money) = Money(amount.subtract(other.amount))

    operator fun times(factor: Int) = Money(amount.multiply(BigDecimal(factor)))

    override fun compareTo(other: Money) = amount.compareTo(other.amount)

    override fun equals(other: Any?) = other is Money && amount == other.amount

    override fun hashCode() = amount.hashCode()

    override fun toString() = amount.toPlainString()

    companion object {
        const val CURRENCY = "BRL"
        private const val SCALE = 2

        val ZERO = Money(BigDecimal.ZERO.setScale(SCALE))

        fun of(value: String) = Money(BigDecimal(value))

        fun roundedHalfUp(value: BigDecimal) = Money(value.setScale(SCALE, RoundingMode.HALF_UP))
    }
}
