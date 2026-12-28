package com.tatudaki.store.admin.infrastructure

import java.time.Duration
import org.springframework.boot.context.properties.ConfigurationProperties

@ConfigurationProperties("tatudaki.admin")
class AdminProperties {
    var username: String? = null
    var passwordHash: String? = null
    var lockout: Lockout = Lockout()

    class Lockout {
        var maxFailures: Int = 5
        var window: Duration = Duration.ofMinutes(15)
    }

    override fun toString(): String = "AdminProperties(username=$username)"
}
