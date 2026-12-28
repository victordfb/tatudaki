package com.tatudaki.store.bff.web.error

import com.tatudaki.store.bff.webtest.FullServerApplication
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import org.junit.jupiter.api.Test
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.web.server.LocalServerPort

@SpringBootTest(
    classes = [FullServerApplication::class],
    webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
    properties = [
        "spring.web.resources.chain.enabled=true",
        "server.error.include-message=never",
        "server.error.include-stacktrace=never",
        "server.error.include-exception=never",
        "server.error.include-binding-errors=never",
    ],
)
class ErrorPagesServerTest {
    @LocalServerPort
    var port: Int = 0

    private fun fetch(path: String, htmx: Boolean = false): HttpResponse<String> {
        val builder = HttpRequest.newBuilder(URI.create("http://localhost:$port$path"))
            .header("Accept", "text/html")
        if (htmx) builder.header("HX-Request", "true")
        return HttpClient.newHttpClient().send(builder.build(), HttpResponse.BodyHandlers.ofString())
    }

    @Test
    fun `an unknown path returns the pt-BR 404 page`() {
        val response = fetch("/nao-existe")
        response.statusCode() shouldBe 404
        response.body() shouldContain "Página não encontrada"
        response.body() shouldContain Regex("""<footer(\s[^>]*)?>""")
        response.body() shouldNotContain "Whitelabel"
        response.body() shouldNotContain "Exception"
    }

    @Test
    fun `a throwing controller returns the pt-BR 500 page without the message`() {
        val response = fetch("/test/boom")
        response.statusCode() shouldBe 500
        response.body() shouldContain "Algo deu errado"
        response.body() shouldNotContain "secret"
        response.body() shouldNotContain "Whitelabel"
        response.body() shouldNotContain "RuntimeException"
        response.body() shouldNotContain "at com."
    }

    @Test
    fun `an htmx request to a failing controller gets only the fragment`() {
        val response = fetch("/test/boom", htmx = true)
        response.statusCode() shouldBe 500
        response.body() shouldContain "error-body"
        response.body() shouldNotContain "<html"
        response.body() shouldNotContain "secret"
    }

    @Test
    fun `not found and invalid app errors answer 404 and 400 end to end`() {
        fetch("/test/not-found").statusCode() shouldBe 404
        fetch("/test/invalid").statusCode() shouldBe 400
        fetch("/test/not-found").body() shouldNotContain "secret"
    }
}
