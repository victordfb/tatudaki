package com.tatudaki.store.mediator

import arrow.core.Either
import arrow.core.left
import arrow.core.right
import com.tatudaki.store.integration.application.handler.GetBaselineMarkerHandler
import com.tatudaki.store.integration.application.query.BaselineMarkerView
import com.tatudaki.store.integration.application.query.GetBaselineMarker
import com.tatudaki.store.integration.domain.BaselineMarker
import com.tatudaki.store.integration.domain.BaselineMarkerRepository
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.sharedkernel.application.Command
import com.tatudaki.store.sharedkernel.application.CommandHandler
import com.tatudaki.store.sharedkernel.application.Query
import com.tatudaki.store.support.runSuspend
import com.trendyol.kediatr.HandlerNotFoundException
import com.trendyol.kediatr.Mediator
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import java.time.Instant
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.SpringBootConfiguration
import org.springframework.boot.autoconfigure.EnableAutoConfiguration
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.context.annotation.Bean
import org.springframework.context.annotation.Import

data class RegisterThing(val name: String) : Command<String>

class RegisterThingHandler : CommandHandler<RegisterThing, String> {
    override suspend fun handle(request: RegisterThing): Either<AppError, String> =
        if (request.name.isBlank()) AppError.Invalid("name must not be blank").left() else request.name.uppercase().right()
}

data class OrphanQuery(val id: Int) : Query<String>

@SpringBootTest(
    classes = [MediatorDispatchTest.Config::class],
    webEnvironment = SpringBootTest.WebEnvironment.NONE,
)
class MediatorDispatchTest {
    @SpringBootConfiguration
    @EnableAutoConfiguration(
        excludeName = [
            "org.springframework.boot.jdbc.autoconfigure.DataSourceAutoConfiguration",
            "org.springframework.boot.hibernate.autoconfigure.HibernateJpaAutoConfiguration",
            "org.springframework.boot.flyway.autoconfigure.FlywayAutoConfiguration",
        ],
    )
    @Import(GetBaselineMarkerHandler::class)
    class Config {
        @Bean
        fun markers(): BaselineMarkerRepository = object : BaselineMarkerRepository {
            override fun find(id: Short) = if (id == 1.toShort()) BaselineMarker(1, CREATED_AT) else null
        }

        @Bean
        fun registerThingHandler() = RegisterThingHandler()
    }

    @Autowired
    lateinit var mediator: Mediator

    @Test
    fun `a query goes through the real mediator and returns Right`() {
        runSuspend { mediator.send(GetBaselineMarker(1)) } shouldBe BaselineMarkerView(1, CREATED_AT).right()
    }

    @Test
    fun `an expected failure is a Left value and not an exception`() {
        runSuspend { mediator.send(GetBaselineMarker(9)) } shouldBe AppError.NotFound("Baseline marker 9 not found").left()
    }

    @Test
    fun `an invalid command returns Left without an exception`() {
        runSuspend { mediator.send(RegisterThing("  ")) } shouldBe AppError.Invalid("name must not be blank").left()
    }

    @Test
    fun `a valid command returns Right`() {
        runSuspend { mediator.send(RegisterThing("tatu")) } shouldBe "TATU".right()
    }

    @Test
    fun `a request with no handler fails at dispatch with HandlerNotFoundException`() {
        shouldThrow<HandlerNotFoundException> { runSuspend { mediator.send(OrphanQuery(1)) } }
    }

    companion object {
        val CREATED_AT: Instant = Instant.parse("2026-01-01T00:00:00Z")
    }
}
