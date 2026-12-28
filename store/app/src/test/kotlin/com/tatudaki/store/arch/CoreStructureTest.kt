package com.tatudaki.store.arch

import com.tngtech.archunit.core.domain.JavaClasses
import com.tngtech.archunit.core.importer.ClassFileImporter
import com.tngtech.archunit.core.importer.ImportOption
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class CoreStructureTest {
    private val layers = listOf("domain", "application", "infrastructure")
    private val expectedContexts = StoreArchRules.CONTEXTS + "sharedkernel"
    private val nonCoreRoots = setOf("bff", "api", "app", "archfixtures")

    private fun contextsIn(classes: JavaClasses, root: String): Set<String> = classes
        .map { it.packageName }
        .filter { it.startsWith("$root.") }
        .map { it.removePrefix("$root.").substringBefore('.') }
        .filterNot { root == StoreArchRules.ROOT && it in nonCoreRoots }
        .toSet()

    private fun missingLayers(classes: JavaClasses, root: String, contexts: Collection<String>): List<String> =
        contexts.flatMap { context ->
            layers.mapNotNull { layer ->
                val pkg = "$root.$context.$layer"
                val present = classes.any { it.packageName == pkg || it.packageName.startsWith("$pkg.") }
                if (present) null else pkg
            }
        }

    private val real = ClassFileImporter().withImportOption(ImportOption.DoNotIncludeTests()).importPackages(StoreArchRules.ROOT)

    @Test
    fun `the eleven expected package prefixes are the ten contexts and the shared kernel`() {
        expectedContexts.size shouldBe 11
        expectedContexts.toSet().size shouldBe 11
    }

    @Test
    fun `every context and the shared kernel has the three layers`() {
        missingLayers(real, StoreArchRules.ROOT, expectedContexts).shouldBeEmpty()
    }

    @Test
    fun `core has exactly the expected contexts and no layer-less extra package`() {
        contextsIn(real, StoreArchRules.ROOT).sorted() shouldContainExactly expectedContexts.sorted()
    }

    @Test
    fun `a context with only a domain package is reported`() {
        val fixture = ClassFileImporter().importPackages("com.tatudaki.store.archfixtures.layerless")
        val root = "com.tatudaki.store.archfixtures.layerless"
        contextsIn(fixture, root) shouldContainExactly setOf("shipping")
        missingLayers(fixture, root, listOf("shipping")) shouldContainExactly listOf(
            "$root.shipping.application",
            "$root.shipping.infrastructure",
        )
    }

    @Test
    fun `a context with all layers is not reported`() {
        val fixture = ClassFileImporter().importPackages("com.tatudaki.store.archfixtures.complete")
        missingLayers(fixture, "com.tatudaki.store.archfixtures.complete", listOf("shipping")).shouldBeEmpty()
    }

    @Test
    fun `a missing expected context is reported`() {
        val fixture = ClassFileImporter().importPackages("com.tatudaki.store.archfixtures.complete")
        missingLayers(fixture, "com.tatudaki.store.archfixtures.complete", listOf("billing")).size shouldBe 3
    }

    @Test
    fun `the admin placeholder layer markers are gone and the layers hold real classes`() {
        real.map { it.simpleName }.filter { it.startsWith("Admin") && it.endsWith("Layer") }.shouldBeEmpty()
        missingLayers(real, StoreArchRules.ROOT, listOf("admin")).shouldBeEmpty()
    }
}
