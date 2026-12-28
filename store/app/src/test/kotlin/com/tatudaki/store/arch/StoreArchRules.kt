package com.tatudaki.store.arch

import com.tngtech.archunit.base.DescribedPredicate
import com.tngtech.archunit.core.domain.JavaClass
import com.tngtech.archunit.core.domain.JavaClass.Predicates.resideInAPackage
import com.tngtech.archunit.core.domain.JavaClass.Predicates.resideInAnyPackage
import com.tngtech.archunit.lang.ArchRule
import com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses
import com.tngtech.archunit.library.Architectures.layeredArchitecture

object StoreArchRules {
    const val DOMAIN_FREE_OF_FRAMEWORKS = "domain is free of Spring and JPA"
    const val APPLICATION_NOT_INFRASTRUCTURE = "application does not use infrastructure"
    const val ENTRY_MODULES_DISPATCH_ONLY = "entry modules only dispatch commands/queries"
    const val LAYERS_POINT_INWARD = "layers point inward"
    const val CORE_NOT_ENTRY = "core does not depend on entry modules"

    const val ROOT = "com.tatudaki.store"
    val CONTEXTS = listOf(
        "catalog", "pricing", "servicearea", "ordering", "procurement",
        "fulfillment", "notification", "admin", "reporting", "integration",
    )
    val CORE_PACKAGES = (CONTEXTS + "sharedkernel").map { "$ROOT.$it.." }.toTypedArray()
    val ENTRY_PACKAGES = arrayOf("$ROOT.bff.web..", "$ROOT.api.relay.grpc..")
    val ENTRY_AND_APP_PACKAGES = ENTRY_PACKAGES + "$ROOT.app.."

    private val ALLOWED_FROM_ENTRY = arrayOf(
        "..application.command..",
        "..application.query..",
        "..sharedkernel.domain..",
        "..sharedkernel.application..",
    )

    fun domainFreeOfFrameworks(): ArchRule = noClasses().that().resideInAPackage("..domain..")
        .should().dependOnClassesThat().resideInAnyPackage(
            "org.springframework..",
            "jakarta.persistence..",
            "javax.persistence..",
            "org.hibernate..",
            "org.flywaydb..",
        )
        .`as`(DOMAIN_FREE_OF_FRAMEWORKS)

    fun applicationNotInfrastructure(): ArchRule {
        val forbiddenSpring = resideInAPackage("org.springframework..").and(
            DescribedPredicate.not(
                resideInAnyPackage("org.springframework.stereotype..", "org.springframework.transaction.annotation.."),
            ),
        )
        val forbidden = resideInAnyPackage("..infrastructure..", "jakarta.persistence..", "org.hibernate..").or(forbiddenSpring)
        return noClasses().that().resideInAPackage("..application..")
            .should().dependOnClassesThat(forbidden)
            .`as`(APPLICATION_NOT_INFRASTRUCTURE)
    }

    fun entryModulesDispatchOnly(entryPackages: Array<String> = ENTRY_PACKAGES): ArchRule {
        val ownPackages = resideInAnyPackage(*entryPackages)
        val forbidden = resideInAPackage("$ROOT..")
            .and(DescribedPredicate.not(ownPackages))
            .and(DescribedPredicate.not(resideInAnyPackage(*ALLOWED_FROM_ENTRY)))
        return noClasses().that(ownPackages)
            .should().dependOnClassesThat(forbidden)
            .`as`(ENTRY_MODULES_DISPATCH_ONLY)
    }

    fun layersPointInward(): ArchRule = layeredArchitecture().consideringAllDependencies()
        .layer("Domain").definedBy("..domain..")
        .layer("Application").definedBy("..application..")
        .layer("Infrastructure").definedBy("..infrastructure..")
        .whereLayer("Infrastructure").mayNotBeAccessedByAnyLayer()
        .whereLayer("Application").mayOnlyBeAccessedByLayers("Infrastructure")
        .whereLayer("Domain").mayOnlyBeAccessedByLayers("Application", "Infrastructure")
        .ignoreDependency(resideInAnyPackage(*ENTRY_PACKAGES), DescribedPredicate.alwaysTrue())
        .`as`(LAYERS_POINT_INWARD)

    fun coreNotEntry(
        corePackages: Array<String> = CORE_PACKAGES,
        forbiddenPackages: Array<String> = ENTRY_AND_APP_PACKAGES,
    ): ArchRule = noClasses().that().resideInAnyPackage(*corePackages)
        .should().dependOnClassesThat().resideInAnyPackage(*forbiddenPackages)
        .`as`(CORE_NOT_ENTRY)

    fun all(): List<ArchRule> = listOf(
        domainFreeOfFrameworks(),
        applicationNotInfrastructure(),
        entryModulesDispatchOnly(),
        layersPointInward(),
        coreNotEntry(),
    )
}
