package com.tatudaki.store.bff.web.layout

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
class LayoutSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    private val htmx = Regex("""<script defer src="/webjars/htmx\.org/(?:[0-9.]+/)?dist/htmx\.min\.js"></script>""")
    private val alpine = Regex("""<script defer src="/webjars/alpinejs/(?:[0-9.]+/)?dist/cdn\.min\.js"></script>""")

    private fun page(path: String, language: String? = null): MockHttpServletResponse {
        val request = get(path).also { if (language != null) it.header("Accept-Language", language) }
        return mvc.perform(request).andReturn().response
    }

    @Test
    fun `home renders html 200 with the layout title`() {
        val response = page("/")
        response.status shouldBe 200
        response.contentType shouldBe "text/html;charset=UTF-8"
        response.contentAsString shouldContain "<title>TatuDaki</title>"
    }

    @Test
    fun `a decorated page has the layout head and footer plus its own content`() {
        val html = page("/test/storefront").contentAsString
        html shouldContain """<html lang="pt-BR">"""
        html shouldContain """<meta charset="UTF-8">"""
        html shouldContain """<meta name="viewport" content="width=device-width, initial-scale=1">"""
        html shouldContain "<title>Pagina de teste · TatuDaki</title>"
        html shouldContain """<link rel="stylesheet" href="/css/app.css">"""
        html shouldContain htmx
        html shouldContain alpine
        html shouldContain """<meta name="x-extra" content="1">"""
        html shouldContain Regex("""<header(\s[^>]*)?>""")
        html shouldContain Regex("""<main(\s[^>]*)?>""")
        html shouldContain """<p id="mine">conteudo proprio</p>"""
        html shouldContain Regex("""<footer(\s[^>]*)?>""")
        html shouldContain "TatuDaki · Montagem de PCs"
    }

    @Test
    fun `the storefront header carries the brand text`() {
        val html = page("/test/storefront").contentAsString
        html shouldContain Regex("""<a href="/"[^>]*>(?s:.*?)<span[^>]*>Tatu</span><span[^>]*>Daki</span>(?s:.*?)</a>""")
    }

    @Test
    fun `a page without a title falls back to the brand`() {
        val html = page("/test/untitled").contentAsString
        html shouldContain "<title>TatuDaki</title>"
        html shouldContain """<p id="mine">sem titulo</p>"""
    }

    @Test
    fun `the home page shows the brand heading and formatted samples`() {
        val html = page("/").contentAsString
        html shouldContain "<h1>TatuDaki</h1>"
        html shouldContain "R$ 9.499,00"
        html shouldContain "08/12/2026"
    }

    @Test
    fun `admin layout has noindex, admin title, nav and main slots`() {
        val html = page("/test/admin").contentAsString
        html shouldContain """<html lang="pt-BR">"""
        html shouldContain """<meta charset="UTF-8">"""
        html shouldContain """<meta name="viewport" content="width=device-width, initial-scale=1">"""
        html shouldContain """<meta name="robots" content="noindex,nofollow">"""
        html shouldContain "<title>Painel · TatuDaki Admin</title>"
        html shouldContain Regex("""<nav(\s[^>]*)?><a href="/test/admin">item de menu</a></nav>""")
        html shouldContain Regex("""<main(\s[^>]*)?><p id="mine">conteudo admin</p></main>""")
        html shouldContain htmx
        html shouldContain alpine
    }

    @Test
    fun `the storefront layout is not indexed-blocked`() {
        page("/test/storefront").contentAsString shouldNotContain "noindex"
    }

    @Test
    fun `accept-language en-US still renders pt-BR`() {
        val response = page("/", "en-US")
        response.status shouldBe 200
        val html = response.contentAsString
        html shouldContain """<html lang="pt-BR">"""
        html shouldContain "Monte seu PC com o melhor preço."
        html shouldContain "Exemplo de preço: R$ 9.499,00"
        html shouldContain "TatuDaki · Montagem de PCs"
    }

    @Test
    fun `no message key is left unresolved`() {
        listOf("/", "/test/storefront", "/test/admin").forEach {
            page(it).contentAsString shouldNotContain "??"
        }
    }
}
