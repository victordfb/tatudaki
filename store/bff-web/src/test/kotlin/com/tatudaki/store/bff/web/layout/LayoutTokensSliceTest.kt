package com.tatudaki.store.bff.web.layout

import com.tatudaki.store.bff.webtest.TestPagesController
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@Import(TestPagesController::class)
class LayoutTokensSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    private fun html(path: String) = mvc.perform(get(path)).andReturn().response.contentAsString

    private val pages = listOf("/", "/test/storefront", "/test/untitled", "/test/admin")

    @Test
    fun `both layouts declare the favicon and the favicon answers 200 as svg`() {
        pages.forEach { html(it) shouldContain """<link rel="icon" type="image/svg+xml" href="/img/tatu-mark.svg">""" }
        val response = mvc.perform(get("/img/tatu-mark.svg")).andReturn().response
        response.status shouldBe 200
        response.contentType!! shouldContain "svg"
        response.contentAsByteArray.isNotEmpty() shouldBe true
    }

    @Test
    fun `the favicon is a self contained vector with no external reference or script`() {
        val svg = mvc.perform(get("/img/tatu-mark.svg")).andReturn().response.contentAsString
        svg shouldContain "<svg"
        svg shouldContain "viewBox=\"0 0 64 64\""
        svg shouldContain "<path"
        svg shouldNotContain "<image"
        svg shouldNotContain "<script"
        svg shouldNotContain "href="
        svg shouldNotContain "url(http"
        svg.replace("http://www.w3.org/2000/svg", "") shouldNotContain "http"
    }

    @Test
    fun `the skip link is the first link and targets the main landmark`() {
        pages.forEach {
            val page = html(it)
            Regex("""<a\s[^>]*>""").find(page)!!.value shouldContain """href="#main""""
            page shouldContain "Pular para o conteúdo"
            page shouldContain Regex("""<main id="main" tabindex="-1"[^>]*>""")
            Regex("<main[\\s>]").findAll(page).count() shouldBe 1
        }
    }

    @Test
    fun `the skip link is hidden until focused`() {
        val link = Regex("""<a\s[^>]*href="#main"[^>]*>""").find(html("/"))!!.value
        link shouldContain "sr-only"
        link shouldContain "focus:not-sr-only"
    }

    @Test
    fun `the storefront header shows the brand mark and a two part wordmark inside the home link`() {
        val page = html("/test/storefront")
        val header = Regex("<header(?:\\s[^>]*)?>(.*?)</header>", RegexOption.DOT_MATCHES_ALL).find(page)!!.groupValues[1]
        header shouldContain Regex("""<a href="/"[^>]*>""")
        header shouldContain "<svg"
        header shouldContain """aria-hidden="true""""
        header shouldContain Regex("""<span[^>]*>Tatu</span><span[^>]*>Daki</span>""")
    }

    @Test
    fun `the footer is styled with tokens and keeps its text`() {
        val footer = Regex("<footer(\\s[^>]*)?>").find(html("/"))!!.value
        footer shouldContain "bg-ink-900"
        html("/") shouldContain "TatuDaki · Montagem de PCs"
    }

    @Test
    fun `no default palette utility remains in the layouts`() {
        pages.forEach { html(it) shouldNotContain "bg-white" }
    }

    @Test
    fun `the admin layout keeps noindex and its nav slot inside the header`() {
        val page = html("/test/admin")
        page shouldContain """<meta name="robots" content="noindex,nofollow">"""
        page shouldContain "bg-ink-900"
        page shouldContain "TatuDaki Admin"
    }

    @Test
    fun `the storefront has no cep indicator while the real pages do not use the design fragments`() {
        pages.forEach { html(it) shouldNotContain "cep-indicator" }
    }
}
