package com.tatudaki.store.bff.web.design

import com.tatudaki.store.bff.webtest.ComponentsPageController
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest
@Import(ComponentsPageController::class)
class ComponentFragmentsSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    private val page: String by lazy {
        val response = mvc.perform(get("/test/components")).andReturn().response
        response.status shouldBe 200
        response.contentAsString
    }

    private fun case(id: String): String {
        val match = Regex("<!--case:$id-->(.*?)<!--end:$id-->", RegexOption.DOT_MATCHES_ALL).find(page)
        return checkNotNull(match) { "case $id not rendered" }.groupValues[1].trim()
    }

    private fun tag(html: String, name: String): String =
        checkNotNull(Regex("<$name(\\s[^>]*)?>").find(html)) { "no <$name> in $html" }.value

    private fun count(html: String, token: String) = Regex(token).findAll(html).count()

    private fun hasAttribute(tag: String, name: String) = Regex("""\s$name(=|\s|>|/)""").containsMatchIn(tag)

    private fun visibleText(html: String) = html.replace(Regex("<[^>]+>"), " ").replace(Regex("\\s+"), " ").trim()

    @Test
    fun `the test page renders every case without an unresolved message`() {
        page shouldNotContain "??"
        page shouldNotContain "th:"
        page shouldNotContain "Exception"
    }

    @Test
    fun `brand mark is a decorative currentColor svg with the caller classes`() {
        val svg = tag(case("brand-mark"), "svg")
        svg shouldContain """class="size-9 text-shell-700""""
        svg shouldContain """viewBox="0 0 64 64""""
        svg shouldContain """fill="currentColor""""
        svg shouldContain """aria-hidden="true""""
        case("brand-mark") shouldNotContain "http"
        case("brand-mark") shouldNotContain "<image"
    }

    @Test
    fun `brand wordmark has Tatu and Daki as two spans`() {
        val html = case("brand-wordmark")
        html shouldContain Regex("""<span[^>]*>Tatu</span><span[^>]*>Daki</span>""")
        html.replace(Regex("<[^>]+>"), "") shouldBe "TatuDaki"
        html shouldContain "text-shell-700"
        html shouldContain "text-ink-900"
    }

    @Test
    fun `button defaults to a primary type button of at least 44 px`() {
        val html = case("button-default")
        val open = tag(html, "button")
        open shouldContain """type="button""""
        open shouldContain "bg-shell-700"
        open shouldContain "text-surface"
        open shouldContain "min-h-11"
        hasAttribute(open, "disabled") shouldBe false
        open shouldNotContain "x-on:click"
        visibleText(html) shouldBe "Salvar"
    }

    @Test
    fun `button variants use full literal class names`() {
        tag(case("button-submit"), "button") shouldContain """type="submit""""
        tag(case("button-secondary"), "button") shouldContain "border-shell-700"
        tag(case("button-secondary"), "button") shouldContain "bg-surface"
        tag(case("button-danger"), "button") shouldContain "bg-danger-700"
        tag(case("button-ghost"), "button") shouldContain "bg-transparent"
        tag(case("button-large"), "button") shouldContain "min-h-12"
        tag(case("button-large"), "button") shouldNotContain "min-h-11"
    }

    @Test
    fun `disabled button carries the disabled attribute`() {
        hasAttribute(tag(case("button-disabled"), "button"), "disabled") shouldBe true
        hasAttribute(tag(case("button-default"), "button"), "disabled") shouldBe false
    }

    @Test
    fun `button forwards an alpine click expression`() {
        tag(case("button-alpine"), "button") shouldContain """x-on:click="open = false""""
    }

    @Test
    fun `link renders an anchor styled as a button`() {
        val html = case("link-default")
        val open = tag(html, "a")
        open shouldContain """href="/destino""""
        open shouldContain "bg-shell-700"
        open shouldContain "min-h-11"
        open shouldNotContain "aria-disabled"
        visibleText(html) shouldBe "Ir"
        tag(case("link-secondary-large"), "a") shouldContain "border-shell-700"
        tag(case("link-secondary-large"), "a") shouldContain "min-h-12"
    }

    @Test
    fun `disabled link uses aria-disabled`() {
        tag(case("link-disabled"), "a") shouldContain """aria-disabled="true""""
    }

    @Test
    fun `text input has a visible label tied to the field and no placeholder`() {
        val html = case("input-plain")
        html shouldContain """<label for="nome""""
        visibleText(html) shouldBe "Nome completo"
        val input = tag(html, "input")
        input shouldContain """id="nome""""
        input shouldContain """name="nome""""
        input shouldContain """type="text""""
        input shouldContain "min-h-11"
        input shouldNotContain "placeholder"
        input shouldNotContain "aria-invalid"
        input shouldNotContain "aria-describedby"
        input shouldNotContain "required"
    }

    @Test
    fun `a required text input shows the obrigatorio text and the hint is described`() {
        val html = case("input-full")
        visibleText(html) shouldContain "E-mail (obrigatório)"
        visibleText(html) shouldContain "Usamos para o recibo"
        html shouldContain """<p id="email-hint""""
        val input = tag(html, "input")
        input shouldContain """type="email""""
        input shouldContain """value="a@b.com""""
        input shouldContain "required"
        input shouldContain """autocomplete="email""""
        input shouldContain """aria-describedby="email-hint""""
        input shouldNotContain "aria-invalid"
    }

    @Test
    fun `an error wires aria-invalid and aria-describedby and shows text`() {
        val html = case("input-error")
        val input = tag(html, "input")
        input shouldContain """aria-invalid="true""""
        input shouldContain """aria-describedby="doc-hint doc-error""""
        input shouldContain "border-danger-700"
        html shouldContain Regex("""<p id="doc-error"[^>]*>Documento inválido</p>""")
        html shouldContain """<p id="doc-hint""""
    }

    @Test
    fun `an error without a hint is described by the error alone`() {
        val input = tag(case("input-error-only"), "input")
        input shouldContain """aria-describedby="obs-error""""
        input shouldContain """aria-invalid="true""""
        input shouldNotContain "required"
    }

    @Test
    fun `checkbox is a real checkbox with a visible label and is never ticked`() {
        val html = case("checkbox-plain")
        val input = tag(html, "input")
        input shouldContain """type="checkbox""""
        input shouldContain """id="aceite""""
        input shouldContain """name="aceite""""
        input shouldNotContain "checked"
        input shouldNotContain "required"
        html shouldContain """<label for="aceite""""
        visibleText(html) shouldBe "Aceito as condições"
    }

    @Test
    fun `a required checkbox shows the obrigatorio text and the hint`() {
        val html = case("checkbox-required")
        tag(html, "input") shouldContain "required"
        tag(html, "input") shouldContain """aria-describedby="prazo-hint""""
        tag(html, "input") shouldNotContain "checked"
        visibleText(html) shouldContain "Entendo o prazo (obrigatório)"
        visibleText(html) shouldContain "Leia com atenção"
    }

    @Test
    fun `a checkbox error is linked by aria-describedby`() {
        val html = case("checkbox-error")
        val input = tag(html, "input")
        input shouldContain """aria-invalid="true""""
        input shouldContain """aria-describedby="prazo2-error""""
        html shouldContain Regex("""<p id="prazo2-error"[^>]*>Marque a caixa</p>""")
    }

    @Test
    fun `a checked parameter passed by a caller cannot pre-tick the checkbox`() {
        tag(case("checkbox-forced"), "input") shouldNotContain "checked"
        case("checkbox-forced") shouldNotContain "checked"
    }

    @Test
    fun `cep field has the numeric postal code attributes`() {
        val html = case("cep-default")
        val input = tag(html, "input")
        input shouldContain """id="cep""""
        input shouldContain """name="cep""""
        input shouldContain """inputmode="numeric""""
        input shouldContain """autocomplete="postal-code""""
        input shouldContain """maxlength="9""""
        input shouldContain """pattern="\d{5}-?\d{3}""""
        input shouldNotContain "placeholder"
        html shouldContain """<label for="cep""""
        visibleText(html) shouldContain "CEP"
        visibleText(html) shouldContain "Somente números, por exemplo 01310-100"
        input shouldContain """aria-describedby="cep-hint""""
    }

    @Test
    fun `cep field accepts id name value and required`() {
        val html = case("cep-custom")
        val input = tag(html, "input")
        input shouldContain """id="entrega-cep""""
        input shouldContain """name="zip""""
        input shouldContain """value="01310-100""""
        input shouldContain "required"
        visibleText(html) shouldContain "CEP (obrigatório)"
    }

    @Test
    fun `cep field error sets aria-invalid and shows the message`() {
        val html = case("cep-error")
        tag(html, "input") shouldContain """aria-invalid="true""""
        tag(html, "input") shouldContain "cep-erro-error"
        visibleText(html) shouldContain "CEP inválido"
    }

    @Test
    fun `pix price is plain text with the pix label and no instalments`() {
        val html = case("price-lg")
        visibleText(html) shouldBe "R$ 9.499,00 no PIX"
        html shouldContain "text-pix-700"
        html shouldContain "text-3xl"
        html shouldNotContain "<img"
        html shouldNotContain "parcel"
        html shouldNotContain "12x"
    }

    @Test
    fun `price size md is smaller and the default is large`() {
        val md = case("price-md")
        md shouldContain "text-xl"
        md shouldNotContain "text-3xl"
        visibleText(md) shouldBe "R$ 1.234,56 no PIX"
        case("price-default") shouldContain "text-3xl"
    }

    @Test
    fun `on demand badge is the text Sob encomenda`() {
        val html = case("badge-on-demand")
        visibleText(html) shouldBe "Sob encomenda"
        html shouldContain "bg-shell-100"
        html shouldContain "text-shell-800"
        html shouldNotContain "<img"
    }

    @Test
    fun `tone badges render their text with their tone classes`() {
        case("badge-pix") shouldContain "bg-pix-50 text-pix-800"
        case("badge-warn") shouldContain "bg-warn-50 text-warn-900"
        case("badge-danger") shouldContain "bg-danger-50 text-danger-800"
        case("badge-info") shouldContain "bg-info-50 text-info-800"
        case("badge-neutral") shouldContain "bg-sand-100 text-ink-900"
        case("badge-default") shouldContain "bg-sand-100 text-ink-900"
        visibleText(case("badge-pix")) shouldBe "Pago"
        visibleText(case("badge-danger")) shouldBe "Cancelado"
        visibleText(case("badge-default")) shouldBe "Sem tom"
    }

    @Test
    fun `coverage served has the positive text and a hidden icon`() {
        val html = case("coverage-served")
        visibleText(html) shouldBe "Entregamos no seu CEP"
        html shouldContain "border-pix-700"
        tag(html, "svg") shouldContain """aria-hidden="true""""
    }

    @Test
    fun `coverage not served has the neutral warning text and a hidden icon`() {
        val html = case("coverage-not-served")
        visibleText(html) shouldBe "Ainda não entregamos no seu CEP"
        html shouldContain "border-warn-edge"
        tag(html, "svg") shouldContain """aria-hidden="true""""
    }

    @Test
    fun `coverage of picks the badge from the flag and renders nothing for null`() {
        visibleText(case("coverage-of-true")) shouldBe "Entregamos no seu CEP"
        visibleText(case("coverage-of-false")) shouldBe "Ainda não entregamos no seu CEP"
        visibleText(case("coverage-of-null")) shouldBe ""
        case("coverage-of-null") shouldNotContain "<svg"
    }

    @Test
    fun `delivery range shows X a Y dias uteis and the single form when equal`() {
        visibleText(case("delivery-range")) shouldBe "Entrega estimada: 10 a 15 dias úteis"
        visibleText(case("delivery-single")) shouldBe "Entrega estimada: 12 dias úteis"
        case("delivery-single") shouldNotContain " a 12"
        tag(case("delivery-range"), "svg") shouldContain """aria-hidden="true""""
    }

    @Test
    fun `pickup range shows both forms`() {
        visibleText(case("pickup-range")) shouldBe "Pronto para retirada em 3 a 5 dias úteis"
        visibleText(case("pickup-single")) shouldBe "Pronto para retirada em 7 dias úteis"
    }

    @Test
    fun `product card for a serviceable CEP shows name price badge and range`() {
        val html = case("card-served")
        val text = visibleText(html)
        text shouldContain "PC Teste"
        text shouldContain "Resumo do PC"
        text shouldContain "R$ 9.499,00 no PIX"
        text shouldContain "Sob encomenda"
        text shouldContain "Entrega estimada: 10 a 15 dias úteis"
        html shouldContain Regex("""<a href="/produto"[^>]*>PC Teste</a>""")
        count(html, "<a[\\s>]") shouldBe 1
        html shouldContain "<h3"
    }

    @Test
    fun `product card keeps price and badge but no range when not serviceable or unknown`() {
        listOf("card-not-served", "card-unknown").forEach {
            val text = visibleText(case(it))
            text shouldContain "R$ 9.499,00 no PIX"
            text shouldContain "Sob encomenda"
            text shouldNotContain "Entrega estimada"
            text shouldNotContain "Entregamos"
        }
    }

    @Test
    fun `alerts use role alert for warn and danger and role status otherwise`() {
        tag(case("alert-warn"), "div") shouldContain """role="alert""""
        tag(case("alert-danger"), "div") shouldContain """role="alert""""
        tag(case("alert-info"), "div") shouldContain """role="status""""
        tag(case("alert-success"), "div") shouldContain """role="status""""
        tag(case("alert-default"), "div") shouldContain """role="status""""
    }

    @Test
    fun `alerts always carry text plus a hidden icon and tone classes`() {
        listOf("info", "success", "warn", "danger", "default").forEach {
            tag(case("alert-$it"), "svg") shouldContain """aria-hidden="true""""
            count(case("alert-$it"), "<svg") shouldBe 1
        }
        visibleText(case("alert-danger")) shouldBe "Erro Texto erro"
        case("alert-danger") shouldContain "border-danger-700 bg-danger-50 text-danger-800"
        case("alert-warn") shouldContain "border-warn-edge bg-warn-50 text-warn-900"
        case("alert-success") shouldContain "border-pix-700 bg-pix-50 text-pix-800"
        case("alert-info") shouldContain "border-info-800 bg-info-50 text-info-800"
        visibleText(case("alert-default")) shouldBe "Sem tom"
    }

    @Test
    fun `table has caption scoped headers and a focusable labelled region`() {
        val html = case("table-right")
        val region = tag(html, "div")
        region shouldContain """role="region""""
        region shouldContain """tabindex="0""""
        region shouldContain """aria-label="Pedidos de teste""""
        region shouldContain "overflow-x-auto"
        html shouldContain Regex("""<caption[^>]*>Pedidos de teste</caption>""")
        count(html, """<th scope="col"""") shouldBe 2
        count(html, "<td") shouldBe 4
        visibleText(html) shouldContain "1001 R$ 10,00 1002 R$ 20,00"
    }

    @Test
    fun `table right aligns only the requested column`() {
        val html = case("table-right")
        count(html, "text-right") shouldBe 3
        Regex("""<th[^>]*text-right[^>]*>Total</th>""").containsMatchIn(html) shouldBe true
        Regex("""<th[^>]*text-right[^>]*>Pedido</th>""").containsMatchIn(html) shouldBe false
        count(case("table-plain"), "text-right") shouldBe 0
    }

    @Test
    fun `form section is a fieldset with legend description and the body`() {
        val html = case("form-section")
        html shouldContain "<fieldset"
        html shouldContain Regex("""<legend[^>]*>Entrega</legend>""")
        html shouldContain "Descrição do grupo"
        html shouldContain """<p id="conteudo-corpo">campo dentro</p>"""
    }

    @Test
    fun `form section without a description renders no description paragraph`() {
        val html = case("form-section-bare")
        html shouldContain Regex("""<legend[^>]*>Sem descrição</legend>""")
        html shouldContain "<p>so corpo</p>"
        count(html, "<p[\\s>]") shouldBe 1
    }

    @Test
    fun `form actions is a right aligned row holding the body`() {
        val html = case("form-actions")
        tag(html, "div") shouldContain "justify-end"
        html shouldContain """<p id="conteudo-acoes">botoes</p>"""
    }

    @Test
    fun `admin nav is labelled and marks only the current item`() {
        val html = case("admin-nav")
        tag(html, "nav") shouldContain """aria-label="Menu do painel""""
        count(html, """aria-current="page"""") shouldBe 1
        html shouldContain Regex("""<a href="/pedidos"[^>]*aria-current="page"[^>]*>Pedidos</a>""")
        html shouldContain Regex("""<a href="/catalogo"(?![^>]*aria-current)[^>]*>Catálogo</a>""")
    }

    @Test
    fun `admin bar shows the brand text and the nav on a dark bar`() {
        val html = case("admin-bar")
        html shouldContain "bg-ink-900"
        visibleText(html) shouldContain "TatuDaki Admin"
        html shouldContain """aria-label="Menu do painel""""
        html shouldContain "Pedidos"
    }

    @Test
    fun `cep indicator without a cep asks to inform it and shows no coverage`() {
        val html = case("indicator-unknown")
        val button = tag(html, "button")
        button shouldContain """id="cep-indicator""""
        button shouldContain """type="button""""
        visibleText(html) shouldBe "Informe seu CEP"
        html shouldNotContain "Entregamos"
    }

    @Test
    fun `cep indicator with a served cep shows the cep and the positive coverage`() {
        val text = visibleText(case("indicator-served"))
        text shouldContain "CEP 01310-100"
        text shouldContain "Entregamos no seu CEP"
        text shouldNotContain "Informe seu CEP"
    }

    @Test
    fun `cep indicator with a not served cep shows the not served coverage`() {
        val text = visibleText(case("indicator-not-served"))
        text shouldContain "CEP 69900-000"
        text shouldContain "Ainda não entregamos no seu CEP"
    }

    @Test
    fun `cep indicator with a cep but no coverage shows only the cep`() {
        val text = visibleText(case("indicator-no-coverage"))
        text shouldBe "CEP 01310-100"
    }

    @Test
    fun `cep indicator accepts a custom id`() {
        val html = case("indicator-custom-id")
        tag(html, "button") shouldContain """id="outro-id""""
        count(html, "cep-indicator") shouldBe 0
    }

    @Test
    fun `cep indicator opens the prompt through an alpine event`() {
        tag(case("indicator-unknown"), "button") shouldContain "open-cep-prompt"
    }

    @Test
    fun `cep prompt is a labelled non modal region visible without javascript`() {
        val html = case("prompt-default")
        val section = tag(html, "section")
        section shouldContain """role="region""""
        section shouldContain """aria-labelledby="cep-prompt-title""""
        section shouldNotContain "aria-modal"
        section shouldNotContain "x-cloak"
        section shouldNotContain "hidden"
        section shouldNotContain "display"
        html shouldContain Regex("""<h2 id="cep-prompt-title"[^>]*>Para onde vamos entregar\?</h2>""")
    }

    @Test
    fun `cep prompt is open by default and alpine handles Escape and the open event`() {
        val section = tag(case("prompt-default"), "section")
        section shouldContain """x-data="{ open: true }""""
        section shouldContain """x-show="open""""
        section shouldContain "x-on:keydown.escape"
        section shouldContain "cep-indicator"
        section shouldContain "x-on:open-cep-prompt.window"
    }

    @Test
    fun `cep prompt has a cep field a submit button and a dismiss button`() {
        val html = case("prompt-default")
        val form = tag(html, "form")
        form shouldContain """action="/buscar""""
        form shouldContain """method="get""""
        tag(html, "input") shouldContain """inputmode="numeric""""
        tag(html, "input") shouldContain """id="cep-prompt-field""""
        html shouldContain Regex("""<button[^>]*type="submit"[^>]*>Ver prazo</button>""")
        val dismiss = Regex("""<button[^>]*>Agora não</button>""").find(html)!!.value
        dismiss shouldContain """type="button""""
        dismiss shouldContain "x-on:click"
        dismiss shouldContain "cep-indicator"
        visibleText(html) shouldContain "Agora não"
    }

    @Test
    fun `cep prompt form method can be overridden`() {
        tag(case("prompt-post"), "form") shouldContain """method="post""""
        tag(case("prompt-post"), "form") shouldContain """action="/salvar""""
    }

    @Test
    fun `no fragment renders a colour style attribute or inline script`() {
        listOf("style=", "<script", "onclick=", "onkeydown=").forEach { page shouldNotContain it }
    }
}
