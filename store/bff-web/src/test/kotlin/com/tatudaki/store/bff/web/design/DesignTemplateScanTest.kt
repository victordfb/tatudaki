package com.tatudaki.store.bff.web.design

import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

object DesignTemplateRules {
    private val palette = "red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|" +
        "purple|fuchsia|pink|rose|slate|gray|zinc|neutral|stone|black|white"
    private val utilities = "bg|text|border|ring|fill|stroke|divide|outline|decoration|accent|shadow"
    private val defaultPalette = Regex("""^(?:[a-z0-9-]+:)*(?:$utilities)-(?:$palette)(?:-\d+)?(?:/\d+)?$""")
    private val classValues = Regex("""(?<![\w:-])(?:th:)?class(?:append)?="([^"]*)"""")
    private val rawTags = listOf("button", "input", "select", "textarea", "table", "img", "svg", "script", "style")

    fun violations(html: String): List<String> {
        val found = mutableListOf<String>()
        if (Regex("""\sstyle\s*=""").containsMatchIn(html)) found += "style attribute"
        rawTags.forEach { tag ->
            if (Regex("""<$tag[\s>/]""", RegexOption.IGNORE_CASE).containsMatchIn(html)) found += "raw <$tag>"
        }
        if (Regex("""(?<!::)#[0-9a-fA-F]{3,8}\b""").containsMatchIn(html)) found += "hex colour"
        if (Regex("""\b(?:rgb|rgba|hsl|hsla|oklch)\(""").containsMatchIn(html)) found += "functional colour"
        if (Regex("""<a\s[^>]*\bclass=""").containsMatchIn(html)) found += "styled anchor"
        classValues.findAll(html).flatMap { it.groupValues[1].split(Regex("\\s+")) }
            .filter { it.isNotBlank() }
            .forEach { token ->
                if (token.contains("[")) found += "arbitrary value class $token"
                if (defaultPalette.matches(token)) found += "default palette class $token"
            }
        return found
    }

    fun usesComponents(html: String): Boolean =
        Regex("""th:(?:replace|insert)="~\{components/""").containsMatchIn(html)
}

class DesignTemplateScanTest {
    private val files = ModuleFiles.templateFiles("design")

    @Test
    fun `the scan covers the six mockup templates`() {
        files.map { it.fileName.toString() }.sorted() shouldBe
            listOf("admin.html", "checkout.html", "components.html", "home.html", "index.html", "product.html")
    }

    @Test
    fun `no mockup contains a forbidden construct`() {
        val all = files.flatMap { file ->
            DesignTemplateRules.violations(ModuleFiles.text(file)).map { "${file.fileName}: $it" }
        }
        all shouldBe emptyList()
    }

    @Test
    fun `every mockup uses at least one shared fragment`() {
        val without = files.filter { !DesignTemplateRules.usesComponents(ModuleFiles.text(it)) }
            .map { it.fileName.toString() }
        without shouldBe emptyList()
    }

    @Test
    fun `a violating sample is caught for every rule`() {
        val sample = """
            <a href="/x" class="rounded px-4">botao</a>
            <button class="bg-red-500 text-white md:hover:border-blue-600/50 w-[300px]" style="color: red">x</button>
            <input type="text"><select></select><textarea></textarea><table></table><img src="a.png"><svg></svg>
            <script>1</script><style>a{}</style>
            <p class="text-#FF0000 ring-gray-300">#fff rgb(0,0,0) hsl(1,2%,3%) oklch(0.5 0.1 20)</p>
        """.trimIndent()
        val found = DesignTemplateRules.violations(sample)
        listOf(
            "style attribute", "raw <button>", "raw <input>", "raw <select>", "raw <textarea>",
            "raw <table>", "raw <img>", "raw <svg>", "raw <script>", "raw <style>", "hex colour",
            "functional colour", "styled anchor", "arbitrary value class w-[300px]",
            "default palette class bg-red-500", "default palette class text-white",
            "default palette class md:hover:border-blue-600/50", "default palette class ring-gray-300",
        ).forEach { found shouldContain it }
        DesignTemplateRules.usesComponents(sample) shouldBe false
    }

    @Test
    fun `a clean sample using brand tokens and layout utilities has no violation`() {
        val sample = """
            <div class="flex flex-col gap-4 max-w-page mx-auto p-6 bg-paper text-ink-900 hover:bg-sand-100">
              <th:block th:replace="~{components/button :: button(label='x')}"></th:block>
              <th:block th:replace="~{components/form-layout :: section(body=~{::#fade})}"></th:block>
              <a th:href="@{/x}">link</a>
            </div>
        """.trimIndent()
        DesignTemplateRules.violations(sample) shouldBe emptyList()
        DesignTemplateRules.usesComponents(sample) shouldBe true
    }

    @Test
    fun `an anchor id selector is not mistaken for a hex colour`() {
        DesignTemplateRules.violations("""<x th:replace="~{c :: s(body=~{::#fade})}"></x>""") shouldBe emptyList()
    }
}
