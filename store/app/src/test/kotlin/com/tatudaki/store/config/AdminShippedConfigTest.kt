package com.tatudaki.store.config

import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldNotContain
import java.io.File
import org.junit.jupiter.api.Test
import org.springframework.boot.Banner
import org.springframework.boot.WebApplicationType
import org.springframework.boot.builder.SpringApplicationBuilder
import org.springframework.context.annotation.Configuration
import org.springframework.core.env.ConfigurableEnvironment
import org.springframework.core.env.MutablePropertySources
import org.springframework.core.env.StandardEnvironment
import org.springframework.core.io.ClassPathResource

class AdminShippedConfigTest {
    @Configuration
    class Empty

    private class IsolatedEnvironment : StandardEnvironment() {
        override fun customizePropertySources(propertySources: MutablePropertySources) = Unit
    }

    private fun <T> env(vararg profiles: String, overrides: Map<String, String> = emptyMap(), block: (ConfigurableEnvironment) -> T): T =
        SpringApplicationBuilder(Empty::class.java)
            .web(WebApplicationType.NONE)
            .bannerMode(Banner.Mode.OFF)
            .logStartupInfo(false)
            .environment(IsolatedEnvironment())
            .profiles(*profiles)
            .properties(overrides)
            .run().use { block(it.environment) }

    private val yaml = ClassPathResource("application.yml").inputStream.use { String(it.readAllBytes(), Charsets.UTF_8) }

    @Test
    fun `session timeout cookie name and tracking are the planned values`() {
        env { e ->
            e.getProperty("server.servlet.session.timeout") shouldBe "30m"
            e.getProperty("server.servlet.session.cookie.name") shouldBe "TATUDAKI_SESSION"
            e.getProperty("server.servlet.session.cookie.http-only") shouldBe "true"
            e.getProperty("server.servlet.session.cookie.same-site") shouldBe "lax"
            e.getProperty("server.servlet.session.tracking-modes") shouldBe "cookie"
        }
    }

    @Test
    fun `the cookie is Secure by default and in prod, and not Secure only in dev`() {
        env { it.getProperty("server.servlet.session.cookie.secure") shouldBe "true" }
        env("prod", overrides = mapOf("STORE_DB_URL" to "jdbc:postgresql://h/d")) {
            it.getProperty("server.servlet.session.cookie.secure") shouldBe "true"
        }
        env("dev") { it.getProperty("server.servlet.session.cookie.secure") shouldBe "false" }
    }

    @Test
    fun `the dev profile keeps every other cookie flag`() {
        env("dev") { e ->
            e.getProperty("server.servlet.session.cookie.http-only") shouldBe "true"
            e.getProperty("server.servlet.session.cookie.same-site") shouldBe "lax"
            e.getProperty("server.servlet.session.timeout") shouldBe "30m"
        }
    }

    @Test
    fun `forwarded headers are honoured so redirects and Secure work behind the tunnel`() {
        env { it.getProperty("server.forward-headers-strategy") shouldBe "framework" }
    }

    @Test
    fun `there is no default admin username and no default password hash`() {
        env { e ->
            e.getProperty("tatudaki.admin.username").orEmpty() shouldBe ""
            e.getProperty("tatudaki.admin.password-hash").orEmpty() shouldBe ""
        }
        env("dev") { e ->
            e.getProperty("tatudaki.admin.username").orEmpty() shouldBe ""
            e.getProperty("tatudaki.admin.password-hash").orEmpty() shouldBe ""
        }
    }

    @Test
    fun `the admin properties are fed only from the documented environment variables`() {
        val lines = yaml.lines().map { it.trim() }
        lines.contains("username: \${STORE_ADMIN_USERNAME:}") shouldBe true
        lines.contains("password-hash: \${STORE_ADMIN_PASSWORD_HASH:}") shouldBe true
        yaml shouldNotContain "\$2a\$"
        yaml shouldNotContain "{bcrypt}"
    }

    @Test
    fun `the environment variables reach the properties`() {
        env(overrides = mapOf("STORE_ADMIN_USERNAME" to "boss", "STORE_ADMIN_PASSWORD_HASH" to "{bcrypt}x")) { e ->
            e.getProperty("tatudaki.admin.username") shouldBe "boss"
            e.getProperty("tatudaki.admin.password-hash") shouldBe "{bcrypt}x"
        }
    }

    @Test
    fun `lockout defaults are 5 failures in 15 minutes`() {
        env { e ->
            e.getProperty("tatudaki.admin.lockout.max-failures") shouldBe "5"
            e.getProperty("tatudaki.admin.lockout.window") shouldBe "15m"
        }
    }

    @Test
    fun `no application yml anywhere commits a bcrypt hash or an admin password`() {
        val root = File("..").canonicalFile
        root.walkTopDown()
            .onEnter { it.name !in setOf("build", ".gradle", ".kotlin", ".idea") }
            .filter { it.isFile && it.name.startsWith("application") && it.extension in setOf("yml", "yaml", "properties") }
            .forEach { file ->
                val text = file.readText(Charsets.UTF_8)
                Regex("""\$2[aby]\$\d\d\$[./A-Za-z0-9]{53}""").containsMatchIn(text) shouldBe false
                text.lines().none { it.trim().startsWith("admin-password") } shouldBe true
            }
    }
}
