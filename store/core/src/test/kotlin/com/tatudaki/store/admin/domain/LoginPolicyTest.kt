package com.tatudaki.store.admin.domain

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import java.time.Duration
import org.junit.jupiter.api.Test

class LoginPolicyTest {
    @Test
    fun `defaults are 5 failures in 15 minutes`() {
        LoginPolicy() shouldBe LoginPolicy(5, Duration.ofMinutes(15))
    }

    @Test
    fun `non positive limits are refused`() {
        shouldThrow<IllegalArgumentException> { LoginPolicy(maxFailures = 0) }
        shouldThrow<IllegalArgumentException> { LoginPolicy(maxFailures = -1) }
        shouldThrow<IllegalArgumentException> { LoginPolicy(window = Duration.ZERO) }
        shouldThrow<IllegalArgumentException> { LoginPolicy(window = Duration.ofSeconds(-1)) }
    }
}
