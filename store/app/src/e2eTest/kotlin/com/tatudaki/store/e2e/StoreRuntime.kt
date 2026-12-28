package com.tatudaki.store.e2e

import com.tatudaki.store.admin.infrastructure.BCryptHasher
import com.tatudaki.store.app.StoreApplication
import org.springframework.boot.builder.SpringApplicationBuilder
import org.springframework.context.ConfigurableApplicationContext
import org.testcontainers.postgresql.PostgreSQLContainer

object StoreRuntime {
    const val ADMIN_USERNAME = "admin"
    const val ADMIN_PASSWORD = "e2e-Admin-Pass-1"

    private val postgresHolder = lazy { PostgreSQLContainer("postgres:17-alpine").also { it.start() } }
    private val postgres by postgresHolder

    private val contextHolder: Lazy<ConfigurableApplicationContext> = lazy {
        SpringApplicationBuilder(StoreApplication::class.java)
            .run(
                "--server.port=0",
                "--spring.profiles.active=dev",
                "--spring.datasource.url=${postgres.jdbcUrl}",
                "--spring.datasource.username=${postgres.username}",
                "--spring.datasource.password=${postgres.password}",
                "--tatudaki.admin.username=$ADMIN_USERNAME",
                "--tatudaki.admin.password-hash=${BCryptHasher.hash(ADMIN_PASSWORD)}",
            )
    }
    private val context by contextHolder

    val baseUrl: String by lazy { "http://127.0.0.1:${context.environment.getRequiredProperty("local.server.port")}" }

    init {
        Runtime.getRuntime().addShutdownHook(
            Thread {
                if (contextHolder.isInitialized()) context.close()
                if (postgresHolder.isInitialized()) postgres.stop()
            },
        )
    }
}
