package com.tatudaki.store.config

import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.config.YamlPropertiesFactoryBean
import org.springframework.core.io.ClassPathResource

class WebShippedConfigTest {
    private val props = YamlPropertiesFactoryBean().apply {
        setResources(ClassPathResource("application.yml"))
    }.`object`!!

    @Test
    fun `error responses never include message, stacktrace or exception`() {
        props.getProperty("server.error.include-message") shouldBe "never"
        props.getProperty("server.error.include-stacktrace") shouldBe "never"
        props.getProperty("server.error.include-exception") shouldBe "never"
        props.getProperty("server.error.include-binding-errors") shouldBe "never"
    }

    @Test
    fun `the resource chain is enabled so versionless webjar urls resolve`() {
        props.getProperty("spring.web.resources.chain.enabled") shouldBe "true"
    }

    @Test
    fun `message keys never fall back to the code`() {
        props.getProperty("spring.messages.use-code-as-default-message") shouldBe null
    }
}
