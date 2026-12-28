package com.tatudaki.store.app

import com.tatudaki.store.integration.application.query.GetBaselineMarker
import com.tatudaki.store.sharedkernel.application.AppError
import com.tatudaki.store.support.PostgresIntegrationTest
import com.tatudaki.store.support.runSuspend
import com.trendyol.kediatr.Mediator
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.beans.factory.annotation.Value
import org.springframework.boot.test.context.SpringBootTest

@SpringBootTest(classes = [StoreApplication::class], webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class StoreApplicationIT : PostgresIntegrationTest() {
    @Autowired
    lateinit var mediator: Mediator

    @Value("\${local.server.port}")
    var port: Int = 0

    @Test
    fun `the full context starts and health is UP including the database`() {
        val request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:$port/actuator/health")).GET().build()
        val response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString())
        response.statusCode() shouldBe 200
        response.body() shouldContain "\"status\":\"UP\""
    }

    @Test
    fun `the mediator reads the baseline marker from PostgreSQL`() {
        val result = runSuspend { mediator.send(GetBaselineMarker(1)) }
        result.isRight() shouldBe true
        result.getOrNull()!!.id shouldBe 1.toShort()
    }

    @Test
    fun `the mediator returns NotFound for an unknown marker`() {
        runSuspend { mediator.send(GetBaselineMarker(99)) }.leftOrNull() shouldBe AppError.NotFound("Baseline marker 99 not found")
    }
}
