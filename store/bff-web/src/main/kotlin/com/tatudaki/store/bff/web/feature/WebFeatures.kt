package com.tatudaki.store.bff.web.feature

import org.springframework.core.env.Environment

class WebFeatures(private val environment: Environment) {
    fun enabled(name: String): Boolean =
        environment.getProperty(WebFeatureName.property(name), Boolean::class.java, false)
}
