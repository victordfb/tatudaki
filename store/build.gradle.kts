import org.gradle.api.tasks.testing.logging.TestExceptionFormat
import org.jetbrains.kotlin.gradle.dsl.JvmTarget
import org.jetbrains.kotlin.gradle.tasks.KotlinCompile

plugins {
    base
    alias(libs.plugins.kotlin.jvm) apply false
    alias(libs.plugins.kotlin.spring) apply false
    alias(libs.plugins.kotlin.jpa) apply false
    alias(libs.plugins.spring.boot) apply false
}

val entryModules = listOf("bff-web", "api-relay-grpc")

subprojects {
    group = "com.tatudaki.store"
    version = "0.1.0-SNAPSHOT"

    apply(plugin = "org.jetbrains.kotlin.jvm")
    apply(plugin = "java-library")

    tasks.withType<JavaCompile>().configureEach { options.release = 17 }
    tasks.withType<KotlinCompile>().configureEach {
        compilerOptions { jvmTarget = JvmTarget.JVM_17 }
    }
    tasks.withType<Test>().configureEach {
        useJUnitPlatform()
        testLogging {
            events("skipped", "failed")
            exceptionFormat = TestExceptionFormat.FULL
        }
        val requireDocker = providers.environmentVariable("REQUIRE_DOCKER").orElse("false")
        inputs.property("requireDocker", requireDocker)
        environment("REQUIRE_DOCKER", requireDocker.get())
    }
}

val verifyModuleDependencies = tasks.register("verifyModuleDependencies") {
    group = "verification"
    description = "Entry modules may depend on :core only; core depends on no module."
    val projectDependencies = provider {
        subprojects.associate { module ->
            module.path to module.configurations
                .filter { it.name in setOf("api", "implementation", "compileOnly", "runtimeOnly") }
                .flatMap { it.dependencies.filterIsInstance<ProjectDependency>() }
                .map { it.path }
                .toSet()
        }
    }
    doLast {
        val all = projectDependencies.get()
        val violations = buildList {
            entryModules.forEach { module ->
                val extra = all.getValue(":$module") - ":core"
                if (extra.isNotEmpty()) add("$module may depend on :core only but depends on $extra")
            }
            if (all.getValue(":core").isNotEmpty()) add("core must not depend on a module: ${all[":core"]}")
        }
        check(violations.isEmpty()) { violations.joinToString("\n") }
    }
}

tasks.named("check") { dependsOn(verifyModuleDependencies) }
