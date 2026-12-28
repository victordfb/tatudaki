package com.tatudaki.store.bff.web.design

import com.tatudaki.store.bff.webtest.FullServerApplication
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.web.server.LocalServerPort
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.ApplicationContext
import org.springframework.context.annotation.Import
import org.springframework.context.annotation.Profile
import org.springframework.stereotype.Controller
import org.springframework.test.context.ActiveProfiles
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.web.bind.annotation.RequestMapping

private val designPaths = listOf(
    "/design", "/design/home", "/design/product", "/design/checkout", "/design/components", "/design/admin",
)

private fun assertGone(mvc: MockMvc, context: ApplicationContext) {
    context.getBeansOfType(DesignController::class.java).size shouldBe 0
    designPaths.forEach { mvc.perform(get(it)).andReturn().response.status shouldBe 404 }
}

@WebMvcTest
@ActiveProfiles("prod")
@Import(DesignController::class)
class DesignGateProdSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Autowired
    lateinit var context: ApplicationContext

    @Test
    fun `prod has no design controller and every path is 404`() = assertGone(mvc, context)
}

@WebMvcTest
@Import(DesignController::class)
class DesignGateNoProfileSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Autowired
    lateinit var context: ApplicationContext

    @Test
    fun `no profile has no design controller and every path is 404`() = assertGone(mvc, context)
}

@WebMvcTest
@ActiveProfiles("test")
@Import(DesignController::class)
class DesignGateTestProfileSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Autowired
    lateinit var context: ApplicationContext

    @Test
    fun `the test profile has no design controller and every path is 404`() = assertGone(mvc, context)
}

@WebMvcTest
@ActiveProfiles("prod", "staging")
@Import(DesignController::class)
class DesignGateOtherProfilesSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Autowired
    lateinit var context: ApplicationContext

    @Test
    fun `any other profile has no design controller and every path is 404`() = assertGone(mvc, context)
}

@WebMvcTest
@ActiveProfiles("dev")
@Import(DesignController::class)
class DesignGateDevSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Autowired
    lateinit var context: ApplicationContext

    @Test
    fun `dev has exactly one design controller and every path is 200`() {
        context.getBeansOfType(DesignController::class.java).size shouldBe 1
        designPaths.forEach { mvc.perform(get(it)).andReturn().response.status shouldBe 200 }
    }

    @Test
    fun `dev together with another profile still serves the pages`() {
        mvc.perform(get("/design/home")).andReturn().response.status shouldBe 200
    }
}

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@ActiveProfiles("dev")
@Import(DesignController::class)
class DesignAxeNotServedSliceTest {
    @Autowired
    lateinit var mvc: MockMvc

    @Test
    fun `axe core is not served by bff-web even in dev`() {
        listOf("/webjars/axe-core/axe.min.js", "/webjars/axe-core/4.14.0/axe.min.js").forEach {
            mvc.perform(get(it)).andReturn().response.status shouldBe 404
        }
    }

    @Test
    fun `axe core is not on the bff-web test classpath`() {
        javaClass.classLoader.getResource("META-INF/resources/webjars/axe-core").shouldBe(null)
    }
}

class DesignControllerAnnotationsTest {
    @Test
    fun `the controller is restricted to the dev profile`() {
        val profile = DesignController::class.java.getAnnotation(Profile::class.java)
        (profile != null) shouldBe true
        profile.value.toList() shouldBe listOf("dev")
    }

    @Test
    fun `the controller is a mvc controller mapped under design`() {
        (DesignController::class.java.getAnnotation(Controller::class.java) != null) shouldBe true
        DesignController::class.java.getAnnotation(RequestMapping::class.java).value.toList() shouldBe
            listOf("/design")
    }

    @Test
    fun `no other class in the design package is a web entry point`() {
        val others = listOf(HomeMockView::class.java, ProductMockView::class.java, CheckoutMockView::class.java)
        others.forEach { (it.getAnnotation(Controller::class.java) == null) shouldBe true }
    }
}

abstract class DesignFullServerGate {
    @LocalServerPort
    var port: Int = 0

    private fun fetch(path: String): HttpResponse<String> {
        val request = HttpRequest.newBuilder(URI.create("http://localhost:$port$path"))
            .header("Accept", "text/html").build()
        return HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString())
    }

    protected fun assertNormalNotFound() {
        designPaths.forEach {
            val response = fetch(it)
            response.statusCode() shouldBe 404
            response.body() shouldContain "Página não encontrada"
            response.body() shouldNotContain "Whitelabel"
            response.body() shouldNotContain "Exception"
            response.body() shouldNotContain "at com."
            response.body() shouldNotContain "Mockup ilustrativo"
        }
    }
}

@SpringBootTest(
    classes = [FullServerApplication::class],
    webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
    properties = [
        "spring.profiles.active=prod",
        "spring.web.resources.chain.enabled=true",
        "server.error.include-message=never",
        "server.error.include-stacktrace=never",
    ],
)
class DesignGateProdServerTest : DesignFullServerGate() {
    @Test
    fun `prod serves the normal 404 page for every design path`() = assertNormalNotFound()
}

@SpringBootTest(
    classes = [FullServerApplication::class],
    webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT,
    properties = [
        "spring.web.resources.chain.enabled=true",
        "server.error.include-message=never",
        "server.error.include-stacktrace=never",
    ],
)
class DesignGateNoProfileServerTest : DesignFullServerGate() {
    @Test
    fun `no profile serves the normal 404 page for every design path`() = assertNormalNotFound()
}
