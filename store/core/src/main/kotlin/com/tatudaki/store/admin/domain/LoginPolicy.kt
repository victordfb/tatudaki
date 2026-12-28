package com.tatudaki.store.admin.domain

import java.time.Duration

data class LoginPolicy(val maxFailures: Int = 5, val window: Duration = Duration.ofMinutes(15)) {
    init {
        require(maxFailures > 0) { "maxFailures must be positive" }
        require(!window.isNegative && !window.isZero) { "window must be positive" }
    }
}
