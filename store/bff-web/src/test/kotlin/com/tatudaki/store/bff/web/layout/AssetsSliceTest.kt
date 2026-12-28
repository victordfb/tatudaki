package com.tatudaki.store.bff.web.layout

import com.tatudaki.store.bff.webtest.TestPagesController
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotMatch
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@Import(TestPagesController::class)
class AssetsSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    private val scriptSrc = Regex("""<script[^>]*\ssrc="([^"]+)"""")
    private val linkHref = Regex("""<link[^>]*\shref="([^"]+)"""")
    private val htmxUrl = Regex("""/webjars/htmx\.org/(?:[0-9.]+/)?dist/htmx\.min\.js""")
    private val alpineUrl = Regex("""/webjars/alpinejs/(?:[0-9.]+/)?dist/cdn\.min\.js""")
    private val anyUrl = Regex("""\s(?:src|href)="([^"]*)"""")
    private val absolute = Regex("""^(?:[a-zA-Z][a-zA-Z0-9+.-]*:|//).*""", RegexOption.DOT_MATCHES_ALL)

    private fun html(path: String) = mvc.perform(get(path)).andReturn().response.contentAsString

    @Test
    fun `every script and stylesheet of the home page answers 200`() {
        val page = html("/")
        val urls = scriptSrc.findAll(page).map { it.groupValues[1] }.toList() +
            linkHref.findAll(page).map { it.groupValues[1] }.toList()
        urls shouldContain "/css/app.css"
        urls.any { it.matches(htmxUrl) } shouldBe true
        urls.any { it.matches(alpineUrl) } shouldBe true
        urls.forEach { url ->
            val response = mvc.perform(get(url)).andReturn().response
            response.status shouldBe 200
            response.contentAsByteArray.isNotEmpty() shouldBe true
        }
    }

    @Test
    fun `versionless webjar paths also resolve`() {
        listOf("/webjars/htmx.org/dist/htmx.min.js", "/webjars/alpinejs/dist/cdn.min.js").forEach {
            mvc.perform(get(it)).andReturn().response.status shouldBe 200
        }
    }

    @Test
    fun `webjar scripts are served as javascript`() {
        val page = html("/")
        val urls = scriptSrc.findAll(page).map { it.groupValues[1] }.toList()
        urls.size shouldBe 2
        urls.forEach {
            val response = mvc.perform(get(it)).andReturn().response
            response.status shouldBe 200
            response.contentType!! shouldContain "javascript"
        }
    }

    @Test
    fun `the stylesheet is served as css`() {
        val response = mvc.perform(get("/css/app.css")).andReturn().response
        response.status shouldBe 200
        response.contentType!! shouldContain "css"
    }

    @Test
    fun `no rendered page loads anything from another host`() {
        val pages = listOf("/", "/test/storefront", "/test/untitled", "/test/admin")
        pages.forEach { path ->
            val urls = anyUrl.findAll(html(path)).map { it.groupValues[1] }.toList()
            (urls.size > 0) shouldBe true
            urls.forEach { it shouldNotMatch absolute }
        }
    }

    @Test
    fun `the stylesheet link is among the extracted urls`() {
        linkHref.findAll(html("/")).map { it.groupValues[1] }.toList() shouldContain "/css/app.css"
    }
}
