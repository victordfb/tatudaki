package com.tatudaki.store.bff.web.layout

import com.tatudaki.store.bff.web.design.ModuleFiles
import io.kotest.matchers.shouldBe
import java.nio.file.Files
import java.util.Properties
import org.junit.jupiter.api.Test

class MessageKeysTest {
    private val keyUse = Regex("""#\{([A-Za-z0-9_.\-]+)""")

    private val defined: Set<String> = Properties().also { props ->
        Files.newBufferedReader(ModuleFiles.webProperties, Charsets.UTF_8).use(props::load)
    }.stringPropertyNames()

    private val parserComment = Regex("<!--/\\*.*?\\*/-->", RegexOption.DOT_MATCHES_ALL)

    private val used: Set<String> = ModuleFiles.templateFiles()
        .flatMap { file ->
            keyUse.findAll(ModuleFiles.text(file).replace(parserComment, "")).map { it.groupValues[1] }.toList()
        }.toSet()

    private val kotlinSources: String = Files.walk(ModuleFiles.module.resolve("src/main/kotlin")).use { stream ->
        stream.filter { it.toString().endsWith(".kt") }.map { ModuleFiles.text(it) }.toList().joinToString("\n")
    }

    @Test
    fun `the scan finds templates and keys`() {
        (ModuleFiles.templateFiles().size >= 20) shouldBe true
        (used.size >= 40) shouldBe true
        (defined.size >= 40) shouldBe true
    }

    @Test
    fun `every message key used by a template exists in web properties`() {
        (used - defined).sorted() shouldBe emptyList()
    }

    @Test
    fun `every key of web properties is used by a template or by kotlin code`() {
        val dead = (defined - used).filter { !kotlinSources.contains("\"$it\"") }
        dead.sorted() shouldBe emptyList()
    }

    @Test
    fun `no message value is blank`() {
        val props = Properties().also { p ->
            Files.newBufferedReader(ModuleFiles.webProperties, Charsets.UTF_8).use(p::load)
        }
        props.stringPropertyNames().filter { props.getProperty(it).isBlank() } shouldBe emptyList()
    }
}
