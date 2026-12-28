package com.tatudaki.store.e2e

import com.microsoft.playwright.Page

object Axe {
    private val tags = listOf("wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa")
    val allowedRules: Set<String> = emptySet()

    fun violations(page: Page, baseUrl: String): List<String> {
        page.addScriptTag(Page.AddScriptTagOptions().setUrl("$baseUrl/webjars/axe-core/axe.min.js"))
        val values = tags.joinToString(",") { "'$it'" }
        val script = """
            async () => {
                const result = await axe.run(document, { runOnly: { type: 'tag', values: [$values] } });
                return result.violations.map(v =>
                    v.id + ' (' + v.impact + '): ' + v.nodes.map(n => n.target.join(' ')).join(' | '));
            }
        """.trimIndent()
        val found = (page.evaluate(script) as List<*>).map { it.toString() }
        return found.filter { line -> allowedRules.none { line.startsWith("$it ") } }
    }
}
