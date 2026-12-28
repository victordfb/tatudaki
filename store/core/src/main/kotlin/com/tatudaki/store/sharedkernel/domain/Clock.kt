package com.tatudaki.store.sharedkernel.domain

import java.time.Instant
import java.time.LocalDate

interface Clock {
    fun now(): Instant

    fun today(): LocalDate
}
