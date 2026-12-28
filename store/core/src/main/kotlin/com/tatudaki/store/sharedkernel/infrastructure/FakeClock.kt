package com.tatudaki.store.sharedkernel.infrastructure

import com.tatudaki.store.sharedkernel.domain.Clock
import java.time.Duration
import java.time.Instant
import java.time.LocalDate

class FakeClock(private var instant: Instant) : Clock {
    override fun now(): Instant = instant

    override fun today(): LocalDate = LocalDate.ofInstant(instant, SaoPauloClock.ZONE)

    fun advance(duration: Duration) {
        instant = instant.plus(duration)
    }
}
