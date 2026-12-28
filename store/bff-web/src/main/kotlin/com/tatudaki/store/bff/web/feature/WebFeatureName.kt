package com.tatudaki.store.bff.web.feature

object WebFeatureName {
    private val VALID = Regex("[a-z][a-z0-9-]*")

    fun validate(name: String): String {
        require(VALID.matches(name)) { "Invalid web feature name '$name': it must match ${VALID.pattern}" }
        return name
    }

    fun property(name: String): String = "tatudaki.web.${validate(name)}.enabled"
}
