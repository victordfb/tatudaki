package com.tatudaki.store.bff.web.design

import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.mock.web.MockHttpServletResponse
import org.springframework.test.context.ActiveProfiles
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@ActiveProfiles("dev")
@Import(DesignController::class)
class DesignPagesSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    private val paths = listOf(
        "/design", "/design/home", "/design/product", "/design/checkout", "/design/components", "/design/admin",
    )

    private fun fetch(path: String): MockHttpServletResponse = mvc.perform(get(path)).andReturn().response

    private fun html(path: String): String = fetch(path).contentAsString

    private fun text(html: String) = html.replace(Regex("<[^>]+>"), " ").replace(Regex("\\s+"), " ")

    private fun count(html: String, regex: String) = Regex(regex).findAll(html).count()

    @Test
    fun `all six pages answer 200 text html with no unresolved key`() {
        paths.forEach {
            val response = fetch(it)
            response.status shouldBe 200
            response.contentType shouldBe "text/html;charset=UTF-8"
            response.contentAsString shouldNotContain "??"
            response.contentAsString shouldNotContain "Exception"
        }
    }

    @Test
    fun `every page is pt-BR with one h1 one main a noindex meta and a titled head`() {
        paths.forEach {
            val html = html(it)
            html shouldContain """<html lang="pt-BR">"""
            count(html, "<h1[\\s>]") shouldBe 1
            count(html, "<main[\\s>]") shouldBe 1
            html shouldContain """<meta name="robots" content="noindex,nofollow">"""
            html shouldContain Regex("""<title>[^<]+ · TatuDaki( Admin)?</title>""")
            html shouldContain Regex("""<main id="main" tabindex="-1"[^>]*>""")
        }
    }

    @Test
    fun `every page title names the mockup`() {
        mapOf(
            "/design" to "Design system", "/design/home" to "Início (mockup)",
            "/design/product" to "Produto (mockup)", "/design/checkout" to "Finalizar compra (mockup)",
            "/design/components" to "Componentes (mockup)", "/design/admin" to "Painel (mockup)",
        ).forEach { (path, title) -> html(path) shouldContain "<title>$title · TatuDaki" }
    }

    @Test
    fun `the skip link is the first link and the favicon is declared`() {
        paths.forEach {
            val html = html(it)
            val firstAnchor = Regex("""<a\s[^>]*>""").find(html)!!.value
            firstAnchor shouldContain """href="#main""""
            html shouldContain """<link rel="icon" type="image/svg+xml" href="/img/tatu-mark.svg">"""
            html shouldContain """<link rel="stylesheet" href="/css/app.css">"""
        }
    }

    @Test
    fun `element ids are unique on every page`() {
        paths.forEach { path ->
            val ids = Regex("""\sid="([^"]+)"""").findAll(html(path)).map { it.groupValues[1] }.toList()
            ids.groupBy { it }.filter { it.value.size > 1 }.keys.toList() shouldBe emptyList()
        }
    }

    @Test
    fun `no page loads anything from another host`() {
        val absolute = Regex("""\s(?:src|href|action)="(?:[a-zA-Z][a-zA-Z0-9+.-]*:|//)[^"]*"""")
        paths.forEach { path -> absolute.findAll(html(path)).map { it.value }.toList() shouldBe emptyList() }
    }

    @Test
    fun `the index links to the five mockups`() {
        val html = html("/design")
        listOf("/design/home", "/design/product", "/design/checkout", "/design/components", "/design/admin")
            .forEach { html shouldContain """href="$it"""" }
        html shouldContain "Mockup ilustrativo"
    }

    @Test
    fun `home shows the cep indicator and the open first visit prompt with three cards`() {
        val html = html("/design/home")
        html shouldContain """id="cep-indicator""""
        text(html) shouldContain "Informe seu CEP"
        html shouldContain """id="cep-prompt-title""""
        text(html) shouldContain "Para onde vamos entregar?"
        text(html) shouldContain "Agora não"
        text(html) shouldContain "Monte seu PC sob encomenda"
        count(html, "<article[\\s>]") shouldBe 3
        count(html, "Sob encomenda") shouldBe 3
        text(html) shouldContain "R$ 9.499,00"
        text(html) shouldNotContain "Entregamos no seu CEP"
        text(html) shouldNotContain "Entrega estimada"
        html shouldContain Regex("""<section role="region" x-data="\{ open: true }"""")
    }

    @Test
    fun `product shows a served cep the on demand badge the pix price and the range`() {
        val text = text(html("/design/product"))
        text shouldContain "CEP 01310-100"
        text shouldContain "Entregamos no seu CEP"
        text shouldContain "Sob encomenda"
        text shouldContain "R$ 9.499,00 no PIX"
        text shouldContain "Entrega estimada: 10 a 15 dias úteis"
        text shouldContain "PC Game Master"
        text shouldNotContain "Informe seu CEP"
        html("/design/product") shouldContain """id="cep-indicator""""
    }

    @Test
    fun `product has a captioned specs table and a buy link to the checkout`() {
        val html = html("/design/product")
        html shouldContain Regex("""<caption[^>]*>Especificações</caption>""")
        count(html, """<th scope="col"""") shouldBe 2
        html shouldContain Regex("""<a href="/design/checkout"[^>]*>Comprar</a>""")
    }

    @Test
    fun `checkout shows the range the cep field the pix total and an error alert`() {
        val html = html("/design/checkout")
        val text = text(html)
        text shouldContain "Entrega estimada: 10 a 15 dias úteis"
        text shouldContain "Entregamos no seu CEP"
        text shouldContain "R$ 9.499,00 no PIX"
        text shouldContain "Total"
        text shouldContain "Pagar com PIX"
        html shouldContain Regex("""<input[^>]*inputmode="numeric"[^>]*>""")
        html shouldContain Regex("""<div role="alert"[^>]*>""")
        text shouldContain "Revise os dados da compra"
        html shouldContain "<fieldset"
    }

    @Test
    fun `checkout deadline checkbox has the exact text and is required never ticked`() {
        val html = html("/design/checkout")
        val ack = "Entendo que este PC é montado sob encomenda e será entregue em até 15 dias úteis"
        val checkbox = Regex("""<input[^>]*type="checkbox"[^>]*>""").find(html)!!.value
        checkbox shouldContain """id="deadline-ack""""
        checkbox shouldContain "required"
        checkbox shouldNotContain "checked"
        count(html, """type="checkbox"""") shouldBe 1
        html shouldContain Regex("""<label for="deadline-ack"[^>]*>""")
        text(html) shouldContain "$ack (obrigatório)"
        html shouldContain Regex("""<span>$ack</span>""")
    }

    @Test
    fun `the cep field of the checkout is required and labelled`() {
        val html = html("/design/checkout")
        html shouldContain """<label for="checkout-cep""""
        Regex("""<input[^>]*id="checkout-cep"[^>]*>""").find(html)!!.value.let {
            it shouldContain "required"
            it shouldContain """value="01310-100""""
            it shouldContain """autocomplete="postal-code""""
        }
    }

    @Test
    fun `components gallery shows every fragment state`() {
        val html = html("/design/components")
        val text = text(html)
        listOf(
            "Entregamos no seu CEP", "Ainda não entregamos no seu CEP", "Sob encomenda",
            "Entrega estimada: 10 a 15 dias úteis", "Entrega estimada: 12 dias úteis",
            "Pronto para retirada em 10 a 15 dias úteis", "Pronto para retirada em 12 dias úteis",
            "Informe seu CEP", "CEP 01310-100", "CEP 69900-000", "R$ 9.499,00 no PIX",
            "Primário", "Secundário", "Perigo", "Discreto", "Desativado", "Grande", "Link como botão",
            "Pago por PIX", "Atenção", "Cancelado", "Novo", "Neutro", "Pedidos de exemplo",
            "Informe o nome completo.", "CEP inválido. Use o formato 01310-100.", "TatuDaki Admin",
        ).forEach { text shouldContain it }
        html shouldContain """aria-invalid="true""""
        count(html, """role="alert"""") shouldBe 2
        count(html, """role="status"""") shouldBe 2 + 1
        count(html, "<article[\\s>]") shouldBe 2
        count(html, """\sdisabled(=|\s|>)""") shouldBe 1
        count(html, """type="checkbox"""") shouldBe 2
        html shouldNotContain "checked"
        listOf("bg-paper", "bg-ink-900", "bg-edge", "bg-warn-edge", "bg-info-800").forEach {
            html shouldContain it
        }
        listOf("text-4xl", "text-3xl", "text-2xl", "text-xl", "text-lg", "text-base", "text-sm", "text-xs")
            .forEach { html shouldContain it }
    }

    @Test
    fun `admin shows the nav with the current item a captioned table and a filter form`() {
        val html = html("/design/admin")
        html shouldContain Regex("""<a href="/design/admin"[^>]*aria-current="page"[^>]*>Pedidos</a>""")
        count(html, """aria-current="page"""") shouldBe 1
        html shouldContain Regex("""<caption[^>]*>Pedidos recentes</caption>""")
        html shouldContain Regex("""<legend[^>]*>Filtrar pedidos</legend>""")
        html shouldContain """<label for="filter-customer""""
        text(html) shouldContain "R$ 9.499,00"
        text(html) shouldContain "Filtrar"
        html shouldContain """<title>Painel (mockup) · TatuDaki Admin</title>"""
        html shouldNotContain """id="cep-indicator""""
    }

    @Test
    fun `every mockup says it is illustrative`() {
        paths.forEach { text(html(it)) shouldContain "Mockup ilustrativo" }
    }

    @Test
    fun `the footer and landmarks are present on every page`() {
        paths.forEach { html(it) shouldContain Regex("""<header(\s[^>]*)?>""") }
        paths.filter { it != "/design/admin" }.forEach { html(it) shouldContain Regex("""<footer(\s[^>]*)?>""") }
    }

    @Test
    fun `an unknown design path is not mapped`() {
        fetch("/design/nao-existe").status shouldBe 404
    }
}
