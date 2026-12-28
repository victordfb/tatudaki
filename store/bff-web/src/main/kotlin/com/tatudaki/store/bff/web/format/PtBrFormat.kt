package com.tatudaki.store.bff.web.format

import com.tatudaki.store.sharedkernel.domain.Money
import java.time.Instant
import java.time.LocalDate

class PtBrFormat(private val formatter: PtBrFormatter = PtBrFormatter()) {
    fun money(value: Money?): String = formatter.money(value)

    fun date(value: Any?): String = when (value) {
        null -> PtBrFormatter.MISSING
        is LocalDate -> formatter.date(value)
        is Instant -> formatter.date(value)
        else -> throw IllegalArgumentException("Cannot format ${value::class.java.name} as a date")
    }

    fun dateTime(value: Instant?): String = formatter.dateTime(value)
}
