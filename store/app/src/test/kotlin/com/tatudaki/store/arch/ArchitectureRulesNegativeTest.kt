package com.tatudaki.store.arch

import com.tngtech.archunit.core.domain.JavaClasses
import com.tngtech.archunit.core.importer.ClassFileImporter
import com.tngtech.archunit.lang.ArchRule
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test

class ArchitectureRulesNegativeTest {
    private fun fixture(name: String): JavaClasses =
        ClassFileImporter().importPackages("com.tatudaki.store.archfixtures.$name")

    private fun failureOf(rule: ArchRule, fixture: JavaClasses): String =
        shouldThrow<AssertionError> { rule.check(fixture) }.message!!

    @Test
    fun `entry modules rule fails when an entry class imports a core domain repository`() {
        val rule = StoreArchRules.entryModulesDispatchOnly(arrayOf("com.tatudaki.store.archfixtures.rule3.entry.."))
        val message = failureOf(rule, fixture("rule3"))
        message shouldContain "entry modules only dispatch commands/queries"
        message shouldContain "EntryUsingDomainRepository"
        message shouldContain "BaselineMarkerRepository"
    }

    @Test
    fun `entry modules rule also rejects handlers and infrastructure`() {
        val rule = StoreArchRules.entryModulesDispatchOnly(arrayOf("com.tatudaki.store.archfixtures.rule3.entry.."))
        val message = failureOf(rule, fixture("rule3"))
        message shouldContain "EntryUsingHandler"
        message shouldContain "EntryUsingInfrastructure"
    }

    @Test
    fun `entry modules rule accepts commands queries sharedkernel and the mediator`() {
        StoreArchRules.entryModulesDispatchOnly(arrayOf("com.tatudaki.store.archfixtures.rule3ok.entry..")).check(fixture("rule3ok"))
    }

    @Test
    fun `domain rule fails on Spring`() {
        val message = failureOf(StoreArchRules.domainFreeOfFrameworks(), fixture("rule1"))
        message shouldContain "domain is free of Spring and JPA"
        message shouldContain "SpringInDomain"
    }

    @Test
    fun `domain rule fails on JPA`() {
        val message = failureOf(StoreArchRules.domainFreeOfFrameworks(), fixture("rule1"))
        message shouldContain "JpaInDomain"
    }

    @Test
    fun `application rule fails on infrastructure`() {
        val message = failureOf(StoreArchRules.applicationNotInfrastructure(), fixture("rule2"))
        message shouldContain "application does not use infrastructure"
        message shouldContain "UsesInfrastructure"
    }

    @Test
    fun `application rule fails on JPA and on Spring beyond stereotypes and transactions`() {
        val message = failureOf(StoreArchRules.applicationNotInfrastructure(), fixture("rule2"))
        message shouldContain "UsesJpa"
        message shouldContain "UsesOtherSpring"
    }

    @Test
    fun `layers rule fails when domain uses application`() {
        val message = failureOf(StoreArchRules.layersPointInward(), fixture("rule4"))
        message shouldContain "layers point inward"
        message shouldContain "DomainUsesApplication"
    }

    @Test
    fun `layers rule fails when domain uses infrastructure`() {
        val message = failureOf(StoreArchRules.layersPointInward(), fixture("rule4b"))
        message shouldContain "DomainUsesInfrastructure"
    }

    @Test
    fun `layers rule fails when application uses infrastructure`() {
        val message = failureOf(StoreArchRules.layersPointInward(), fixture("rule4c"))
        message shouldContain "AppUsesInfrastructure"
    }

    @Test
    fun `core rule fails when core depends on an entry module`() {
        val rule = StoreArchRules.coreNotEntry(
            corePackages = arrayOf("com.tatudaki.store.archfixtures.rule5.core.."),
            forbiddenPackages = arrayOf("com.tatudaki.store.archfixtures.rule5.entry.."),
        )
        val message = failureOf(rule, fixture("rule5"))
        message shouldContain "core does not depend on entry modules"
        message shouldContain "CoreUsesEntry"
    }

    @Test
    fun `core rule fails when core depends on the app module`() {
        val rule = StoreArchRules.coreNotEntry(corePackages = arrayOf("com.tatudaki.store.archfixtures.rule5b.core.."))
        val message = failureOf(rule, fixture("rule5b"))
        message shouldContain "CoreUsesApp"
    }

    @Test
    fun `a rule on a clean fixture does not mention other rules`() {
        val message = failureOf(StoreArchRules.domainFreeOfFrameworks(), fixture("rule1"))
        message shouldNotContain "entry modules only dispatch"
    }
}
