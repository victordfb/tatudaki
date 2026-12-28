package com.tatudaki.store.admin.infrastructure

import com.tatudaki.store.admin.domain.AdminAccount
import com.tatudaki.store.admin.domain.AdminAccountProvider
import com.tatudaki.store.admin.domain.AdminRole
import java.util.concurrent.atomic.AtomicBoolean
import org.slf4j.LoggerFactory
import org.springframework.beans.factory.InitializingBean

class ConfiguredAdminAccountProvider(private val properties: AdminProperties) : AdminAccountProvider, InitializingBean {
    override fun afterPropertiesSet() {
        find()
    }

    private val warned = AtomicBoolean(false)

    override fun find(): AdminAccount? {
        val username = properties.username
        val hash = properties.passwordHash
        if (username.isNullOrBlank() || hash.isNullOrBlank()) {
            if (warned.compareAndSet(false, true)) {
                log.warn("Admin account is not configured (tatudaki.admin.username / password-hash); admin login is disabled")
            }
            return null
        }
        return AdminAccount(username, hash, AdminRole.entries.toSet())
    }

    private companion object {
        val log = LoggerFactory.getLogger(ConfiguredAdminAccountProvider::class.java)
    }
}
