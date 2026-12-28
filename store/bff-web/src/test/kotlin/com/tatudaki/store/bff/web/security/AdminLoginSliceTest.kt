package com.tatudaki.store.bff.web.security

import arrow.core.left
import arrow.core.right
import com.tatudaki.store.admin.application.command.ADMIN_INVALID_MESSAGE
import com.tatudaki.store.admin.application.command.ADMIN_LOCKED_MESSAGE
import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import com.tatudaki.store.admin.application.command.AuthenticatedAdmin
import com.tatudaki.store.bff.webtest.FakeBridgeConfiguration
import com.tatudaki.store.bff.webtest.FakeMediatorBridge
import com.tatudaki.store.sharedkernel.application.AppError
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
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.MvcResult
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@Import(FakeBridgeConfiguration::class)
class AdminLoginSliceTest {
    @Autowired lateinit var mvc: MockMvc

    @Autowired lateinit var bridge: FakeMediatorBridge

    private val both = setOf("CATALOG_ADMIN", "PRICING_APPROVER")

    @BeforeEach
    fun reset() = bridge.reset()

    private fun loginPost(session: MockHttpSession = MockHttpSession(), query: String = "", password: String = "pw") = mvc.perform(
        post("/admin/login$query").session(session).with { it.setRequestedSessionId(session.id); it }.with(csrf()).param("username", "admin").param("password", password),
    ).andReturn()

    private fun MvcResult.location() = response.getHeader("Location")

    private fun page(query: String) = mvc.perform(get("/admin/login$query")).andReturn().response.contentAsString

    @Test
    fun `valid credentials redirect to admin and the user can then reach the shell`() {
        bridge.authenticate = { AuthenticatedAdmin("admin", both).right() }
        val session = MockHttpSession()
        val result = loginPost(session)
        result.response.status shouldBe 302
        result.location() shouldBe "/admin"
        mvc.perform(get("/admin").session(session)).andReturn().response.status shouldBe 200
        bridge.sent shouldBe listOf(AuthenticateAdminCommand("admin", "pw"))
    }

    @Test
    fun `the session id changes on login`() {
        bridge.authenticate = { AuthenticatedAdmin("admin", both).right() }
        val session = MockHttpSession()
        mvc.perform(get("/admin/login").session(session)).andReturn()
        val before = session.id
        loginPost(session)
        (session.id == before) shouldBe false
    }

    @Test
    fun `the provider grants both role authorities`() {
        bridge.authenticate = { AuthenticatedAdmin("admin", setOf("CATALOG_ADMIN")).right() }
        val session = MockHttpSession()
        loginPost(session)
        mvc.perform(get("/admin").session(session)).andReturn().response.status shouldBe 200
    }

    @Test
    fun `invalid credentials redirect to login error and no session is authenticated`() {
        val session = MockHttpSession()
        val result = loginPost(session)
        result.response.status shouldBe 302
        result.location() shouldBe "/admin/login?error"
        mvc.perform(get("/admin").session(session)).andReturn().response.status shouldBe 302
    }

    @Test
    fun `a locked result redirects to login locked`() {
        bridge.authenticate = { AppError.Invalid(ADMIN_LOCKED_MESSAGE).left() }
        loginPost().location() shouldBe "/admin/login?locked"
    }

    @Test
    fun `any non-locked error is a generic failure`() {
        bridge.authenticate = { AppError.NotFound("whatever").left() }
        loginPost().location() shouldBe "/admin/login?error"
        bridge.authenticate = { AppError.Invalid("some internal detail").left() }
        loginPost().location() shouldBe "/admin/login?error"
    }

    @Test
    fun `an error page shows one generic message and the locked page shows the lockout message`() {
        page("?error") shouldContain ADMIN_INVALID_MESSAGE
        page("?error") shouldNotContain ADMIN_LOCKED_MESSAGE
        page("?locked") shouldContain ADMIN_LOCKED_MESSAGE
        page("?locked") shouldNotContain ADMIN_INVALID_MESSAGE
    }

    @Test
    fun `expired and logout notices render and the plain page shows none of the notices`() {
        page("?expired") shouldContain "Sua sessão expirou"
        page("?logout") shouldContain "Você saiu."
        val plain = page("")
        listOf(ADMIN_INVALID_MESSAGE, ADMIN_LOCKED_MESSAGE, "Sua sessão expirou", "Você saiu.").forEach { plain shouldNotContain it }
    }

    @Test
    fun `the form carries the csrf field, a 72 char limit and does not echo input`() {
        val html = page("?error&username=<script>alert(1)</script>")
        html shouldContain """name="_csrf""""
        html shouldContain """<meta name="_csrf""""
        html shouldContain """maxlength="72""""
        html shouldContain """type="password""""
        html shouldContain """method="post""""
        html shouldContain """action="/admin/login""""
        html shouldContain "noindex"
        html shouldNotContain "<script>alert(1)"
        html shouldNotContain "??"
        html shouldContain "Acesso administrativo"
    }

    @Test
    fun `redirect style parameters are ignored and an external url is never followed`() {
        bridge.authenticate = { AuthenticatedAdmin("admin", both).right() }
        listOf("redirect", "continue", "next", "returnUrl", "redirect_uri", "url").forEach { name ->
            val result = loginPost(query = "?$name=https://evil.example/x")
            result.location() shouldBe "/admin"
        }
    }

    @Test
    fun `a saved local admin request is honoured after login`() {
        bridge.authenticate = { AuthenticatedAdmin("admin", both).right() }
        val session = MockHttpSession()
        mvc.perform(get("/admin/audit").session(session)).andReturn().response.status shouldBe 302
        val location = loginPost(session).location()!!
        location.removePrefix("http://localhost").substringBefore('?') shouldBe "/admin/audit"
    }

    @Test
    fun `a failure from the mediator layer never authenticates`() {
        bridge.authenticate = { throw IllegalStateException("audit store down") }
        val session = MockHttpSession()
        runCatching { loginPost(session) }
        mvc.perform(get("/admin").session(session)).andReturn().response.status shouldBe 302
    }

    @Test
    fun `login with the GET verb does not authenticate`() {
        bridge.authenticate = { AuthenticatedAdmin("admin", both).right() }
        mvc.perform(get("/admin/login").param("username", "admin").param("password", "pw")).andReturn()
        bridge.sent.size shouldBe 0
    }

    @Test
    fun `blank credentials are forwarded to the mediator for auditing and fail`() {
        val result = mvc.perform(post("/admin/login").session(MockHttpSession()).with(csrf())).andReturn()
        result.location() shouldBe "/admin/login?error"
        bridge.sent.first() shouldBe AuthenticateAdminCommand("", "")
    }

    @Test
    fun `a failed login dispatches exactly one authenticate command so it is audited and counted once`() {
        loginPost()
        bridge.sent.size shouldBe 1
    }

    @Test
    fun `a locked login dispatches exactly one authenticate command`() {
        bridge.authenticate = { AppError.Invalid(ADMIN_LOCKED_MESSAGE).left() }
        loginPost()
        bridge.sent.size shouldBe 1
    }
}
