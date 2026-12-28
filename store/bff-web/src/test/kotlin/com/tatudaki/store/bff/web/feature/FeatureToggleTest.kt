package com.tatudaki.store.bff.web.feature

import com.tatudaki.store.bff.webtest.BadNameComponent
import com.tatudaki.store.bff.webtest.BlankNameComponent
import com.tatudaki.store.bff.webtest.SampleComponent
import com.tatudaki.store.bff.webtest.SampleFeatureController
import com.tatudaki.store.bff.webtest.TestPagesController
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.runner.ApplicationContextRunner
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

class ConditionalOnWebFeatureTest {
    private val runner = ApplicationContextRunner()

    @Test
    fun `the component is absent when the property is missing`() {
        runner.withUserConfiguration(SampleComponent::class.java).run {
            it.getBeansOfType(SampleComponent::class.java).size shouldBe 0
        }
    }

    @Test
    fun `the component is absent when the property is false`() {
        runner.withUserConfiguration(SampleComponent::class.java)
            .withPropertyValues("tatudaki.web.sample.enabled=false")
            .run { it.getBeansOfType(SampleComponent::class.java).size shouldBe 0 }
    }

    @Test
    fun `the component is a bean when the property is true`() {
        runner.withUserConfiguration(SampleComponent::class.java)
            .withPropertyValues("tatudaki.web.sample.enabled=true")
            .run { it.getBeansOfType(SampleComponent::class.java).size shouldBe 1 }
    }

    @Test
    fun `another feature property does not enable it`() {
        runner.withUserConfiguration(SampleComponent::class.java)
            .withPropertyValues("tatudaki.web.other.enabled=true")
            .run { it.getBeansOfType(SampleComponent::class.java).size shouldBe 0 }
    }

    @Test
    fun `an invalid feature name fails the startup naming it`() {
        runner.withUserConfiguration(BadNameComponent::class.java).run {
            val messages = generateSequence(it.startupFailure) { e -> e.cause }.map { e -> e.message ?: "" }
            messages.any { m -> m.contains("'Bad Name'") } shouldBe true
        }
    }

    @Test
    fun `a blank feature name fails the startup`() {
        runner.withUserConfiguration(BlankNameComponent::class.java).run {
            val failure = it.startupFailure
            (failure != null) shouldBe true
            generateSequence(failure) { e -> e.cause }
                .any { e -> e is IllegalArgumentException && e.message!!.contains("''") } shouldBe true
        }
    }
}

@WebMvcTest(properties = ["tatudaki.web.sample.enabled=true"])
@Import(SampleFeatureController::class, TestPagesController::class)
class FeatureOnSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Test
    fun `the guarded controller answers 200`() {
        val response = mvc.perform(get("/sample")).andReturn().response
        response.status shouldBe 200
        response.contentAsString shouldBe "sample on"
    }

    @Test
    fun `the guarded fragment is present`() {
        val html = mvc.perform(get("/test/feature")).andReturn().response.contentAsString
        html shouldContain """<div id="guarded">guarded content</div>"""
    }
}

@WebMvcTest
@Import(SampleFeatureController::class, TestPagesController::class)
class FeatureOffSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Autowired
    lateinit var features: WebFeatures

    @Test
    fun `the guarded controller has no mapping when off`() {
        mvc.perform(get("/sample")).andReturn().response.status shouldBe 404
    }

    @Test
    fun `the guarded fragment is absent when off`() {
        val html = mvc.perform(get("/test/feature")).andReturn().response.contentAsString
        html shouldNotContain "guarded"
        html shouldContain "always"
    }

    @Test
    fun `features bean rejects invalid names and defaults to off`() {
        features.enabled("sample") shouldBe false
        io.kotest.assertions.throwables.shouldThrow<IllegalArgumentException> { features.enabled("") }
    }

    @Test
    fun `the storefront layout ships an empty header hook`() {
        val html = mvc.perform(get("/")).andReturn().response.contentAsString
        html shouldContain Regex("""<header(\s[^>]*)?>""")
        html shouldNotContain "early-cep"
    }
}
