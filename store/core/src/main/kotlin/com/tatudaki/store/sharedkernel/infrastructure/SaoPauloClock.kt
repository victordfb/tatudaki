package com.tatudaki.store.sharedkernel.infrastructure

import com.tatudaki.store.sharedkernel.domain.Clock
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId

class SaoPauloClock(private val source: java.time.Clock = java.time.Clock.systemUTC()) : Clock {
    override fun now(): Instant = source.instant()

    override fun today(): LocalDate = LocalDate.ofInstant(source.instant(), ZONE)

    companion object {
        val ZONE: ZoneId = ZoneId.of("America/Sao_Paulo")
    }
}
