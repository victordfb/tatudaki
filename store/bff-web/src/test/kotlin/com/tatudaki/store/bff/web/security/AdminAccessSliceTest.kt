package com.tatudaki.store.bff.web.security

import com.tatudaki.store.admin.application.command.RecordAdminLogoutCommand
import com.tatudaki.store.bff.webtest.FakeBridgeConfiguration
import com.tatudaki.store.bff.webtest.FakeMediatorBridge
import com.tatudaki.store.bff.webtest.TestPagesController
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.mock.web.MockHttpSession
import org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf
import org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.user
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.MvcResult
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@Import(TestPagesController::class, FakeBridgeConfiguration::class)
class AdminAccessSliceTest {
    @Autowired lateinit var mvc: MockMvc

    @Autowired lateinit var bridge: FakeMediatorBridge

    @BeforeEach
    fun reset() = bridge.reset()

    private fun admin(vararg roles: String) = user("admin").roles(*roles)

    private fun MvcResult.status() = response.status

    private fun sessionWithCsrfToken(): MockHttpSession {
        val session = MockHttpSession()
        mvc.perform(get("/admin/login").session(session)).andReturn().status() shouldBe 200
        return session
    }

    private fun MvcResult.location(): String? = response.getHeader("Location")

    @Test
    fun `anonymous GET admin and admin audit redirect to the login page`() {
        listOf("/admin", "/admin/audit", "/admin/anything").forEach { path ->
            val result = mvc.perform(get(path)).andReturn()
            result.status() shouldBe 302
            result.location()!!.removePrefix("http://localhost") shouldBe "/admin/login"
        }
    }

    @Test
    fun `the login page is public and a trailing path variant is still protected`() {
        mvc.perform(get("/admin/login")).andReturn().status() shouldBe 200
        mvc.perform(get("/admin/")).andReturn().status() shouldBe 302
        mvc.perform(get("/admin/audit/")).andReturn().status() shouldBe 302
    }

    @Test
    fun `storefront pages stay public and sessionless`() {
        listOf("/", "/test/storefront").forEach { path ->
            val result = mvc.perform(get(path)).andReturn()
            result.status() shouldBe 200
            result.request.getSession(false) shouldBe null
            result.response.getHeaders("Set-Cookie").shouldBeEmpty()
        }
    }

    @Test
    fun `actuator health and unknown public paths are never redirected to the login`() {
        listOf("/actuator/health", "/css/app.css", "/nao-existe").forEach { path ->
            val result = mvc.perform(get(path)).andReturn()
            (result.status() in listOf(301, 302, 401, 403)) shouldBe false
        }
    }

    @Test
    fun `anonymous htmx requests get 401 with HX-Redirect and no redirect`() {
        val result = mvc.perform(get("/admin").header("HX-Request", "true")).andReturn()
        result.status() shouldBe 401
        result.response.getHeader("HX-Redirect") shouldBe "/admin/login"
        result.location() shouldBe null
    }

    @Test
    fun `an authenticated user with an unrelated role gets 403 and no exception text`() {
        val result = mvc.perform(get("/admin").with(admin("CUSTOMER"))).andReturn()
        result.status() shouldBe 403
        result.response.contentAsString shouldNotContain "AccessDenied"
        result.response.contentAsString shouldNotContain "Exception"
    }

    @Test
    fun `either admin role reaches the shell`() {
        mvc.perform(get("/admin").with(admin("CATALOG_ADMIN"))).andReturn().status() shouldBe 200
        mvc.perform(get("/admin").with(admin("PRICING_APPROVER"))).andReturn().status() shouldBe 200
    }

    @Test
    fun `admin responses are not cacheable`() {
        val result = mvc.perform(get("/admin").with(admin("CATALOG_ADMIN"))).andReturn()
        (result.response.getHeader("Cache-Control") ?: "") shouldContain "no-store"
    }

    @Test
    fun `security headers keep frame denial and nosniff`() {
        val result = mvc.perform(get("/admin/login")).andReturn()
        result.response.getHeader("X-Frame-Options") shouldBe "DENY"
        result.response.getHeader("X-Content-Type-Options") shouldBe "nosniff"
    }

    @Test
    fun `a stale requested session id on admin redirects to login expired and clears the cookie`() {
        val result = mvc.perform(
            get("/admin").with { request ->
                request.setRequestedSessionId("stale-session-id")
                request.isRequestedSessionIdFromCookie
                request
            },
        ).andReturn()
        result.status() shouldBe 302
        result.location() shouldBe "/admin/login?expired"
        val cookie = result.response.getHeaders("Set-Cookie").firstOrNull { it.startsWith("TATUDAKI_SESSION=") }
        (cookie ?: "") shouldContain "Max-Age=0"
    }

    @Test
    fun `a stale session on an htmx request gets 401 and HX-Redirect`() {
        val result = mvc.perform(
            get("/admin/audit").header("HX-Request", "true").with { request ->
                request.setRequestedSessionId("stale-session-id")
                request
            },
        ).andReturn()
        result.status() shouldBe 401
        result.response.getHeader("HX-Redirect") shouldBe "/admin/login"
    }

    @Test
    fun `an admin POST without a token is 403 with a live session and nothing is dispatched`() {
        val session = sessionWithCsrfToken()
        val result = mvc.perform(post("/admin/logout").session(session).with(admin("CATALOG_ADMIN"))).andReturn()
        result.status() shouldBe 403
        bridge.sent.shouldBeEmpty()
        session.isInvalid shouldBe false
    }

    @Test
    fun `any admin path POST without a token is refused and with a token passes the csrf filter`() {
        val session = sessionWithCsrfToken()
        mvc.perform(post("/admin/catalog").session(session).with(admin("CATALOG_ADMIN"))).andReturn().status() shouldBe 403
        val withToken = mvc.perform(post("/admin/catalog").session(session).with(admin("CATALOG_ADMIN")).with(csrf())).andReturn()
        (withToken.status() == 403) shouldBe false
    }

    @Test
    fun `a login POST without a token is refused and the command is never dispatched`() {
        val session = sessionWithCsrfToken()
        val result = mvc.perform(post("/admin/login").session(session).param("username", "admin").param("password", "x")).andReturn()
        result.status() shouldBe 403
        bridge.sent.shouldBeEmpty()
    }

    @Test
    fun `a POST in a session that never received a token is treated as expired and still dispatches nothing`() {
        val result = mvc.perform(post("/admin/logout").session(MockHttpSession()).with(admin("CATALOG_ADMIN"))).andReturn()
        result.status() shouldBe 302
        result.location() shouldBe "/admin/login?expired"
        bridge.sent.shouldBeEmpty()
    }

    @Test
    fun `the public chain has no csrf yet so a public POST is not forbidden`() {
        val result = mvc.perform(post("/test/storefront")).andReturn()
        (result.status() == 403) shouldBe false
        result.request.getSession(false) shouldBe null
    }

    @Test
    fun `logout with a token redirects, invalidates the session and dispatches one command for the principal`() {
        val session = MockHttpSession()
        val result = mvc.perform(
            post("/admin/logout").session(session).with(admin("CATALOG_ADMIN")).with(csrf()).param("username", "evil").param("actor", "evil"),
        ).andReturn()
        result.status() shouldBe 302
        result.location() shouldBe "/admin/login?logout"
        session.isInvalid shouldBe true
        bridge.sent.filterIsInstance<RecordAdminLogoutCommand>() shouldBe listOf(RecordAdminLogoutCommand("admin"))
    }

    @Test
    fun `logout deletes the session cookie`() {
        val result = mvc.perform(post("/admin/logout").session(MockHttpSession()).with(admin("CATALOG_ADMIN")).with(csrf())).andReturn()
        val cookie = result.response.getHeaders("Set-Cookie").firstOrNull { it.startsWith("TATUDAKI_SESSION=") }
        (cookie ?: "") shouldContain "Max-Age=0"
    }

    @Test
    fun `GET logout does not log out`() {
        val session = MockHttpSession()
        val result = mvc.perform(get("/admin/logout").session(session).with(admin("CATALOG_ADMIN"))).andReturn()
        session.isInvalid shouldBe false
        bridge.sent.shouldBeEmpty()
        (result.location() ?: "") shouldNotContain "logout"
    }

    @Test
    fun `a failing logout audit is logged and does not block the logout`() {
        bridge.logout = { com.tatudaki.store.sharedkernel.application.AppError.Invalid("audit down").let { e -> arrow.core.Either.Left(e) } }
        val session = MockHttpSession()
        val result = mvc.perform(post("/admin/logout").session(session).with(admin("CATALOG_ADMIN")).with(csrf())).andReturn()
        result.status() shouldBe 302
        session.isInvalid shouldBe true
    }

    @Test
    fun `logout without authentication dispatches nothing`() {
        mvc.perform(post("/admin/logout").session(MockHttpSession()).with(csrf())).andReturn()
        bridge.sent.shouldBeEmpty()
    }

    @Test
    fun `a request without any session and without a token to logout is treated as an expired session`() {
        val result = mvc.perform(post("/admin/logout")).andReturn()
        result.status() shouldBe 302
        result.location() shouldBe "/admin/login?expired"
        bridge.sent.shouldBeEmpty()
    }
}
