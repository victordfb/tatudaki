package com.tatudaki.store.arch

import com.tngtech.archunit.core.importer.ClassFileImporter
import com.tngtech.archunit.core.importer.ImportOption
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class ArchitectureRulesTest {
    private val classes = ClassFileImporter()
        .withImportOption(ImportOption.DoNotIncludeTests())
        .importPackages(StoreArchRules.ROOT)

    @Test
    fun `real code is imported without test fixtures`() {
        classes.any { it.name.startsWith("com.tatudaki.store.integration.domain.") } shouldBe true
        classes.any { it.name.startsWith("com.tatudaki.store.bff.web.") } shouldBe true
        classes.any { it.name.startsWith("com.tatudaki.store.archfixtures.") } shouldBe false
    }

    @Test
    fun `domain is free of Spring and JPA`() = StoreArchRules.domainFreeOfFrameworks().check(classes)

    @Test
    fun `application does not use infrastructure`() = StoreArchRules.applicationNotInfrastructure().check(classes)

    @Test
    fun `entry modules only dispatch commands and queries`() = StoreArchRules.entryModulesDispatchOnly().check(classes)

    @Test
    fun `layers point inward`() = StoreArchRules.layersPointInward().check(classes)

    @Test
    fun `core does not depend on entry modules`() = StoreArchRules.coreNotEntry().check(classes)

    @Test
    fun `rule names are the documented descriptions`() {
        StoreArchRules.all().map { it.description } shouldBe listOf(
            "domain is free of Spring and JPA",
            "application does not use infrastructure",
            "entry modules only dispatch commands/queries",
            "layers point inward",
            "core does not depend on entry modules",
        )
    }
}
