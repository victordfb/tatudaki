package com.tatudaki.store.mediator

import io.kotest.matchers.types.shouldBeInstanceOf
import org.springframework.beans.factory.BeanCreationException
import org.junit.jupiter.api.Test
import org.springframework.boot.WebApplicationType
import org.springframework.boot.builder.SpringApplicationBuilder
import org.springframework.boot.autoconfigure.EnableAutoConfiguration
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Configuration

class DuplicateHandlerTest {
    @Configuration
    @EnableAutoConfiguration(
        excludeName = [
            "org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration",
            "org.springframework.boot.hibernate.autoconfigure.HibernateJpaAutoConfiguration",
            "org.springframework.boot.flyway.autoconfigure.FlywayAutoConfiguration",
        ],
    )
    class TwoHandlers {
        @Bean
        fun first() = RegisterThingHandler()

        @Bean
        fun second() = RegisterThingHandler()
    }

    @Test
    fun `two handlers for one request type are not silently accepted`() {
        val outcome = runCatching {
            SpringApplicationBuilder(TwoHandlers::class.java).web(WebApplicationType.NONE).logStartupInfo(false).run().close()
        }
        outcome.exceptionOrNull().shouldBeInstanceOf<BeanCreationException>()
    }
}
