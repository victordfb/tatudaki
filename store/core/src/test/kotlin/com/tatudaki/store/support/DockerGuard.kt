package com.tatudaki.store.support

import org.testcontainers.DockerClientFactory

object DockerGuard {
    const val REQUIRE_DOCKER = "REQUIRE_DOCKER"

    fun requireDocker(env: Map<String, String> = System.getenv()): Boolean =
        env[REQUIRE_DOCKER]?.trim().equals("true", ignoreCase = true)

    fun problem(required: Boolean, available: Boolean): String? =
        if (required && !available) "Docker is required (REQUIRE_DOCKER=true) but no Docker daemon is available" else null

    fun dockerAvailable(): Boolean = runCatching { DockerClientFactory.instance().isDockerAvailable }.getOrDefault(false)
}
