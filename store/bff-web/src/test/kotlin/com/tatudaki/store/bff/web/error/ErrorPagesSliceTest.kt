package com.tatudaki.store.bff.web.error

import com.tatudaki.store.bff.webtest.TestPagesController
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.mock.web.MockHttpServletResponse
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@Import(TestPagesController::class)
class ErrorPagesSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    private fun errorDispatch(status: Int, htmx: Boolean = false): MockHttpServletResponse {
        val request = get("/error")
            .accept("text/html")
            .requestAttr("jakarta.servlet.error.status_code", status)
            .requestAttr("jakarta.servlet.error.request_uri", "/nao-existe")
        if (htmx) request.header("HX-Request", "true")
        return mvc.perform(request).andReturn().response
    }

    private fun assertClean(html: String) {
        html shouldNotContain "Whitelabel"
        html shouldNotContain "Exception"
        html shouldNotContain "at com."
        html shouldNotContain "secret"
        html shouldNotContain "??"
    }

    @Test
    fun `404 renders the pt-BR not found page in the storefront layout`() {
        val response = errorDispatch(404)
        response.status shouldBe 404
        val html = response.contentAsString
        html shouldContain "Página não encontrada"
        html shouldContain "Não encontramos a página que você procura."
        html shouldContain "<title>Página não encontrada · TatuDaki</title>"
        html shouldContain Regex("""<footer(\s[^>]*)?>""")
        html shouldContain """<link rel="stylesheet" href="/css/app.css">"""
        assertClean(html)
    }

    @Test
    fun `5xx renders the pt-BR generic server error page`() {
        val response = errorDispatch(500)
        response.status shouldBe 500
        val html = response.contentAsString
        html shouldContain "Algo deu errado"
        html shouldContain "Tivemos um problema do nosso lado."
        html shouldContain Regex("""<footer(\s[^>]*)?>""")
        assertClean(html)
        errorDispatch(503).status shouldBe 503
    }

    @Test
    fun `other 4xx renders the generic client error page`() {
        val response = errorDispatch(400)
        response.status shouldBe 400
        response.contentAsString shouldContain "Não foi possível concluir"
        assertClean(response.contentAsString)
    }

    @Test
    fun `not found and invalid app errors map to 404 and 400 through the helper`() {
        mvc.perform(get("/test/not-found")).andReturn().response.status shouldBe 404
        mvc.perform(get("/test/invalid")).andReturn().response.status shouldBe 400
    }

    @Test
    fun `htmx error requests get only the fragment with the same status`() {
        listOf(404, 400, 500).forEach { status ->
            val response = errorDispatch(status, htmx = true)
            response.status shouldBe status
            val html = response.contentAsString
            html shouldContain """id="error-body""""
            html shouldContain "Algo deu errado"
            html shouldNotContain "<html"
            html shouldNotContain "<head"
            html shouldNotContain "<footer"
            html shouldNotContain "<script"
            assertClean(html)
        }
    }

    @Test
    fun `a non htmx request never gets the bare fragment`() {
        errorDispatch(404).contentAsString shouldContain "<html"
    }
}
