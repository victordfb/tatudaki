package com.tatudaki.store.config

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test
import org.springframework.boot.Banner
import org.springframework.boot.WebApplicationType
import org.springframework.boot.builder.SpringApplicationBuilder
import org.springframework.context.annotation.Configuration
import org.springframework.core.env.ConfigurableEnvironment
import org.springframework.core.env.StandardEnvironment

class DatasourceProfilesTest {
    private val port = 5432

    @Configuration
    class Empty

    private class IsolatedEnvironment : StandardEnvironment() {
        override fun customizePropertySources(propertySources: org.springframework.core.env.MutablePropertySources) = Unit
    }

    private fun <T> withEnvironment(vararg profiles: String, overrides: Map<String, String> = emptyMap(), block: (ConfigurableEnvironment) -> T): T {
        val builder = SpringApplicationBuilder(Empty::class.java)
            .web(WebApplicationType.NONE)
            .bannerMode(Banner.Mode.OFF)
            .logStartupInfo(false)
            .environment(IsolatedEnvironment())
            .profiles(*profiles)
            .properties(overrides)
        return builder.run().use { block(it.environment) }
    }

    @Test
    fun `dev points at tatudaki_store_dev on the default host`() {
        withEnvironment("dev") { env ->
            env.getProperty("spring.datasource.url") shouldBe "jdbc:postgresql://localhost:$port/tatudaki_store_dev"
            env.getProperty("spring.datasource.username") shouldBe "tatudaki_store_dev"
        }
    }

    @Test
    fun `prod uses tatudaki_store as the default user and STORE_DB_URL as the url`() {
        withEnvironment("prod", overrides = mapOf("STORE_DB_URL" to "jdbc:postgresql://db.example:5433/tatudaki_store")) { env ->
            env.getProperty("spring.datasource.url") shouldBe "jdbc:postgresql://db.example:5433/tatudaki_store"
            env.getProperty("spring.datasource.username") shouldBe "tatudaki_store"
        }
    }

    @Test
    fun `STORE_DB_URL overrides the dev url`() {
        withEnvironment("dev", overrides = mapOf("STORE_DB_URL" to "jdbc:postgresql://other-host:6543/tatudaki_store_dev")) { env ->
            env.getProperty("spring.datasource.url") shouldBe "jdbc:postgresql://other-host:6543/tatudaki_store_dev"
        }
    }

    @Test
    fun `STORE_DB_USER overrides the default user in both profiles`() {
        withEnvironment("dev", overrides = mapOf("STORE_DB_USER" to "custom")) { it.getProperty("spring.datasource.username") shouldBe "custom" }
        withEnvironment("prod", overrides = mapOf("STORE_DB_URL" to "jdbc:postgresql://h/d", "STORE_DB_USER" to "custom")) {
            it.getProperty("spring.datasource.username") shouldBe "custom"
        }
    }

    @Test
    fun `prod without STORE_DB_URL cannot resolve a datasource url`() {
        withEnvironment("prod") { env ->
            shouldThrow<IllegalArgumentException> { env.getProperty("spring.datasource.url") }
        }
    }

    @Test
    fun `no profile and the test profile define no datasource url`() {
        withEnvironment { it.getProperty("spring.datasource.url") shouldBe null }
        withEnvironment("test") { it.getProperty("spring.datasource.url") shouldBe null }
    }

    @Test
    fun `the password has no committed default`() {
        withEnvironment("dev") { it.getProperty("spring.datasource.password").orEmpty() shouldBe "" }
        withEnvironment("dev", overrides = mapOf("STORE_DB_PASSWORD" to "from-env")) {
            it.getProperty("spring.datasource.password") shouldBe "from-env"
        }
    }

    @Test
    fun `common JPA and Flyway settings are strict`() {
        withEnvironment("dev") { env ->
            env.getProperty("spring.jpa.hibernate.ddl-auto") shouldBe "validate"
            env.getProperty("spring.jpa.open-in-view") shouldBe "false"
            env.getProperty("spring.flyway.enabled") shouldBe "true"
            env.getProperty("spring.flyway.baseline-on-migrate") shouldBe "false"
            env.getProperty("management.endpoints.web.exposure.include") shouldBe "health"
        }
    }
}
