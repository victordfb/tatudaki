package com.tatudaki.store.config

import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import java.io.File
import org.junit.jupiter.api.Test

class RepositoryHygieneTest {
    private val storeRoot = File("..").canonicalFile

    private fun files(vararg extensions: String): List<File> = storeRoot.walkTopDown()
        .onEnter { it.name !in setOf("build", ".gradle", ".kotlin", ".idea") }
        .filter { it.isFile && it.extension in extensions }
        .toList()

    @Test
    fun `store root is found`() {
        File(storeRoot, "settings.gradle.kts").isFile shouldBe true
    }

    @Test
    fun `no H2 anywhere in build files or configuration`() {
        files("kts", "toml", "yml", "yaml", "properties")
            .filter { it.name != "gradle-wrapper.properties" }
            .filter { Regex("h2", RegexOption.IGNORE_CASE).containsMatchIn(it.readText()) }
            .map { it.relativeTo(storeRoot).path }
            .shouldBeEmpty()
    }

    @Test
    fun `no test source points at a fixed local database`() {
        val forbidden = listOf("local" + "host:5432", "local" + "platform")
        files("kt")
            .filter { "src${File.separator}test" in it.path }
            .filter { file -> forbidden.any { file.readText().contains(it, ignoreCase = true) } }
            .map { it.relativeTo(storeRoot).path }
            .shouldBeEmpty()
    }

    @Test
    fun `no datasource password is committed in application yml`() {
        files("yml", "yaml").filter { it.name.startsWith("application") }.forEach { file ->
            file.readLines().filter { it.trim().startsWith("password:") }.forEach { line ->
                line.trim() shouldBe "password: \${STORE_DB_PASSWORD:}"
            }
        }
    }
}
