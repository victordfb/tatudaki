package com.tatudaki.store.admin.infrastructure

import com.tatudaki.store.admin.domain.AdminAccountProvider
import com.tatudaki.store.admin.domain.LoginPolicy
import com.tatudaki.store.admin.domain.PasswordVerifier
import org.springframework.boot.context.properties.EnableConfigurationProperties
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration

@Configuration(proxyBeanMethods = false)
@EnableConfigurationProperties(AdminProperties::class)
class AdminConfiguration {
    @Bean
    fun adminAccountProvider(properties: AdminProperties): AdminAccountProvider =
        ConfiguredAdminAccountProvider(properties)

    @Bean
    fun passwordVerifier(): PasswordVerifier = BCryptPasswordVerifier()

    @Bean
    fun loginPolicy(properties: AdminProperties): LoginPolicy =
        LoginPolicy(properties.lockout.maxFailures, properties.lockout.window)
}
