package com.tatudaki.store.bff.web.design

import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.nio.file.FileVisitResult
import java.nio.file.Files
import java.nio.file.Path
import java.nio.file.SimpleFileVisitor
import java.nio.file.attribute.BasicFileAttributes
import org.junit.jupiter.api.Test

class ThemeTokensTest {
    private val css = ModuleFiles.text(ModuleFiles.appCss)
    private val compiled by lazy {
        val stream = checkNotNull(javaClass.getResourceAsStream("/static/css/app.css")) { "no compiled css" }
        stream.use { String(it.readAllBytes(), Charsets.UTF_8) }
    }

    private val colorTokens = listOf(
        "paper", "surface", "sand-100", "sand-200", "edge", "line", "ink-900", "ink-700", "ink-600",
        "shell-100", "shell-700", "shell-800", "pix-50", "pix-700", "pix-800", "danger-50", "danger-700",
        "danger-800", "warn-50", "warn-900", "warn-edge", "info-50", "info-800",
    )

    @Test
    fun `app css has a theme block that clears the default palette`() {
        css shouldContain "@theme"
        css shouldContain "--color-*: initial;"
    }

    @Test
    fun `every brand colour token is declared with a hex value`() {
        val tokens = Contrast.tokens(css)
        colorTokens.forEach { (tokens[it] != null) shouldBe true }
        tokens.keys.toList().sorted() shouldBe colorTokens.sorted()
    }

    @Test
    fun `the type scale, font, spacing, radius, shadow and container tokens exist`() {
        listOf("xs", "sm", "base", "lg", "xl", "2xl", "3xl", "4xl").forEach {
            css shouldContain "--text-$it:"
            css shouldContain "--text-$it--line-height:"
        }
        css shouldContain "--font-sans:"
        css shouldContain "--spacing: 0.25rem;"
        css shouldContain "--radius-sm: 0.25rem;"
        css shouldContain "--radius-md: 0.5rem;"
        css shouldContain "--radius-lg: 0.75rem;"
        css shouldContain "--shadow-card:"
        css shouldContain "--container-page: 72rem;"
    }

    @Test
    fun `the font stack is the system stack`() {
        val stack = Regex("""--font-sans:([^;]+);""").find(css)!!.groupValues[1]
        stack shouldContain "system-ui"
        stack shouldContain "sans-serif"
    }

    @Test
    fun `the base layer has the focus ring, x-cloak and reduced motion rules`() {
        css shouldContain "@layer base"
        css shouldContain ":focus-visible"
        css shouldContain "outline: 3px solid var(--color-shell-700)"
        css shouldContain "[x-cloak]"
        css shouldContain "display: none !important"
        css shouldContain "prefers-reduced-motion: reduce"
    }

    @Test
    fun `the tailwind input keeps the source scan of templates and kotlin`() {
        css shouldContain """@import "tailwindcss" source(none);"""
        css shouldContain """@source "../resources/templates";"""
        css shouldContain """@source "../kotlin";"""
    }

    @Test
    fun `no font face and no external url in the stylesheet`() {
        css shouldNotContain "@font-face"
        Regex("""https?://|url\(\s*["']?//""").containsMatchIn(css) shouldBe false
        val withoutComments = compiled.replace(Regex("/\\*.*?\\*/", RegexOption.DOT_MATCHES_ALL), "")
        Regex("""https?://|@font-face|url\(""").containsMatchIn(withoutComments) shouldBe false
    }

    @Test
    fun `no tailwind config file exists anywhere in the repository`() {
        val skipped = setOf(".git", "build", "node_modules", ".gradle", ".venv", "venv", ".idea", ".cache")
        val found = mutableListOf<Path>()
        Files.walkFileTree(
            ModuleFiles.repositoryRoot,
            object : SimpleFileVisitor<Path>() {
                override fun preVisitDirectory(dir: Path, attrs: BasicFileAttributes): FileVisitResult =
                    if (dir.fileName?.toString() in skipped) FileVisitResult.SKIP_SUBTREE else FileVisitResult.CONTINUE

                override fun visitFile(file: Path, attrs: BasicFileAttributes): FileVisitResult {
                    if (file.fileName.toString().startsWith("tailwind.config.")) found.add(file)
                    return FileVisitResult.CONTINUE
                }
            },
        )
        found.shouldBeEmpty()
    }

    @Test
    fun `the compiled stylesheet has brand variables and no default palette variable`() {
        compiled shouldContain "--color-shell-700"
        compiled shouldContain ".bg-paper"
        listOf("red", "blue", "gray", "slate", "green", "zinc", "amber", "indigo", "white", "black").forEach {
            compiled shouldNotContain "--color-$it-"
        }
        compiled shouldNotContain "--color-white:"
        compiled shouldNotContain "--color-black:"
    }

    @Test
    fun `transparent survives the palette reset`() {
        compiled shouldContain ".bg-transparent"
    }

    @Test
    fun `a default palette utility generates no css`() {
        listOf(".bg-white", ".text-gray-500", ".bg-red-500", ".border-blue-600").forEach {
            compiled shouldNotContain it
        }
    }

    @Test
    fun `every class used by a template or layout generates css`() {
        val missing = mutableSetOf<String>()
        ModuleFiles.templateFiles().forEach { file ->
            classTokens(ModuleFiles.text(file)).forEach { token ->
                if (!compiled.contains("." + escape(token))) missing += "${file.fileName}: $token"
            }
        }
        missing.toList().sorted() shouldBe emptyList()
    }

    private fun classTokens(html: String): Set<String> {
        val plain = Regex("""(?<![\w:-])class="([^"]*)"""").findAll(html).map { it.groupValues[1] }
        val appended = Regex("""th:class(?:append)?="([^"]*)"""").findAll(html).flatMap { attr ->
            val withoutComparisons = attr.groupValues[1].replace(Regex("""[!=]=\s*'[^']*'"""), "")
            Regex("""'([^']*)'""").findAll(withoutComparisons).map { it.groupValues[1] }
        }
        return (plain + appended).flatMap { it.split(Regex("\\s+")) }
            .filter { it.isNotBlank() && !it.contains("\${") && !it.contains("th:") }.toSet()
    }

    private fun escape(token: String): String =
        token.replace("\\", "\\\\").replace(":", "\\:").replace("/", "\\/").replace(".", "\\.")
            .replace("[", "\\[").replace("]", "\\]").replace("%", "\\%").replace("(", "\\(").replace(")", "\\)")
            .replace(",", "\\,")
}
