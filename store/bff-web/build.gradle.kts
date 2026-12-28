plugins {
    alias(libs.plugins.kotlin.spring)
}

dependencies {
    api(project(":core"))
    implementation(libs.spring.boot.starter.webmvc)
}
