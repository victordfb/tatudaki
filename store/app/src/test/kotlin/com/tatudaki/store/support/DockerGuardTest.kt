package com.tatudaki.store.support

import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.Test

class DockerGuardTest {
    @Test
    fun `missing Docker is a problem only when required`() {
        DockerGuard.problem(required = true, available = false)!! shouldContain "Docker is required"
        DockerGuard.problem(required = true, available = true) shouldBe null
        DockerGuard.problem(required = false, available = false) shouldBe null
        DockerGuard.problem(required = false, available = true) shouldBe null
    }

    @Test
    fun `REQUIRE_DOCKER is read from the environment`() {
        DockerGuard.requireDocker(mapOf("REQUIRE_DOCKER" to "true")) shouldBe true
        DockerGuard.requireDocker(mapOf("REQUIRE_DOCKER" to "TRUE")) shouldBe true
        DockerGuard.requireDocker(mapOf("REQUIRE_DOCKER" to "false")) shouldBe false
        DockerGuard.requireDocker(emptyMap()) shouldBe false
    }

    @Test
    fun `Docker daemon must be available when REQUIRE_DOCKER is true`() {
        assumeTrue(DockerGuard.requireDocker(), "REQUIRE_DOCKER is not true; Testcontainers tests may be skipped")
        val problem = DockerGuard.problem(required = true, available = DockerGuard.dockerAvailable())
        problem shouldBe null
    }
}
