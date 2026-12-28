package com.tatudaki.store.bff.web.format

import com.tatudaki.store.sharedkernel.domain.Money
import java.text.DecimalFormat
import java.text.DecimalFormatSymbols
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

class PtBrFormatter {
    fun money(value: Money?): String {
        if (value == null) return MISSING
        val digits = DecimalFormat("#,##0.00", SYMBOLS).format(value.amount.abs())
        val sign = if (value.amount.signum() < 0) "-" else ""
        return "${sign}R$ $digits"
    }

    fun date(value: LocalDate?): String = value?.format(DATE) ?: MISSING

    fun date(value: Instant?): String = value?.atZone(ZONE)?.format(DATE) ?: MISSING

    fun dateTime(value: Instant?): String = value?.atZone(ZONE)?.format(DATE_TIME) ?: MISSING

    companion object {
        const val MISSING = "—"
        private val ZONE = ZoneId.of("America/Sao_Paulo")
        private val DATE = DateTimeFormatter.ofPattern("dd/MM/yyyy", Locale.ROOT)
        private val DATE_TIME = DateTimeFormatter.ofPattern("dd/MM/yyyy HH:mm", Locale.ROOT)
        private val SYMBOLS = DecimalFormatSymbols(Locale.ROOT).apply {
            decimalSeparator = ','
            groupingSeparator = '.'
        }
    }
}
