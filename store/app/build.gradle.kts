plugins {
    alias(libs.plugins.kotlin.spring)
    alias(libs.plugins.spring.boot)
}

dependencies {
    implementation(project(":core"))
    implementation(project(":bff-web"))
    implementation(project(":api-relay-grpc"))
    implementation(libs.spring.boot.starter.actuator)

    testImplementation(libs.spring.boot.starter.test)
    testImplementation(libs.spring.boot.testcontainers)
    testImplementation(libs.testcontainers.junit.jupiter)
    testImplementation(libs.testcontainers.postgresql)
    testImplementation(libs.archunit.junit5)
    testImplementation(libs.kotest.assertions.core)
    testImplementation(libs.kotlinx.coroutines.core)
    testRuntimeOnly("org.junit.platform:junit-platform-launcher")
}

val e2eTestSourceSet = sourceSets.create("e2eTest")

configurations["e2eTestImplementation"].extendsFrom(configurations.implementation.get(), configurations.testImplementation.get())
configurations["e2eTestRuntimeOnly"].extendsFrom(configurations.runtimeOnly.get(), configurations.testRuntimeOnly.get())

dependencies {
    "e2eTestImplementation"(sourceSets.main.get().output)
    "e2eTestImplementation"(sourceSets.test.get().output)
    "e2eTestImplementation"(libs.cucumber.java)
    "e2eTestImplementation"(libs.playwright)
    "e2eTestImplementation"(libs.junit.platform.suite)
    "e2eTestRuntimeOnly"(libs.cucumber.junit.platform.engine)
    "e2eTestRuntimeOnly"(libs.webjars.axe.core)
}

val e2eTest = tasks.register<Test>("e2eTest") {
    group = "verification"
    description = "Cucumber + Playwright end-to-end suite against the running app (needs Docker and Chromium)."
    testClassesDirs = e2eTestSourceSet.output.classesDirs
    classpath = e2eTestSourceSet.runtimeClasspath
    shouldRunAfter(tasks.test)
}

tasks.register<JavaExec>("installPlaywrightChromium") {
    group = "verification"
    description = "Downloads the Chromium build Playwright drives (CI runs it; locally only when needed)."
    classpath = e2eTestSourceSet.runtimeClasspath
    mainClass = "com.microsoft.playwright.CLI"
    args("install", "--with-deps", "chromium")
}

tasks.check { dependsOn(e2eTest) }

tasks.jar { enabled = false }
