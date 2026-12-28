package com.tatudaki.store.arch

import com.tngtech.archunit.core.importer.ClassFileImporter
import com.tngtech.archunit.core.importer.ImportOption
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldNotBeEmpty
import org.junit.jupiter.api.Test

class BffWebPackagesTest {
    private val classes = ClassFileImporter()
        .withImportOption(ImportOption.DoNotIncludeTests())
        .importPackages("com.tatudaki.store.bff.web")
    private val forbidden = setOf("domain", "application", "infrastructure")
    private val relativePackages = classes.map { it.packageName.removePrefix("com.tatudaki.store.bff.web") }
        .map { it.removePrefix(".") }.filter { it.isNotEmpty() }.toSet()

    @Test
    fun `bff-web has real classes`() {
        classes.shouldNotBeEmpty()
    }

    @Test
    fun `no bff-web package is named domain, application or infrastructure`() {
        val offenders = classes.map { it.packageName }.filter { name -> name.split('.').any { it in forbidden } }
        offenders.shouldBeEmpty()
    }

    @Test
    fun `bff-web uses the planned packages`() {
        listOf("config", "format", "feature", "error", "page", "design", "security").forEach { relativePackages shouldContain it }
    }
}
