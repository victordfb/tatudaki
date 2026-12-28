package com.tatudaki.store.bff.web.feature

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

class WebFeatureNameTest {
    @Test
    fun `valid names build the property`() {
        WebFeatureName.property("sample") shouldBe "tatudaki.web.sample.enabled"
        WebFeatureName.property("early-cep-check") shouldBe "tatudaki.web.early-cep-check.enabled"
        WebFeatureName.property("a1") shouldBe "tatudaki.web.a1.enabled"
    }

    @Test
    fun `blank and malformed names fail naming the value`() {
        listOf("", " ", "Sample", "1abc", "-a", "a_b", "a b", "a.b", "A").forEach { name ->
            val error = shouldThrow<IllegalArgumentException> { WebFeatureName.validate(name) }
            error.message!! shouldContain "'$name'"
        }
    }
}
