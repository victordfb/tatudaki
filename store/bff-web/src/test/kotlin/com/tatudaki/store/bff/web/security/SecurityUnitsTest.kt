package com.tatudaki.store.bff.web.security

import arrow.core.left
import arrow.core.right
import com.tatudaki.store.admin.application.command.ADMIN_INVALID_MESSAGE
import com.tatudaki.store.admin.application.command.ADMIN_LOCKED_MESSAGE
import com.tatudaki.store.admin.application.command.AuthenticateAdminCommand
import com.tatudaki.store.admin.application.command.AuthenticatedAdmin
import com.tatudaki.store.admin.application.command.RecordAdminLogoutCommand
import com.tatudaki.store.bff.webtest.FakeMediatorBridge
import com.tatudaki.store.sharedkernel.application.AppError
import com.trendyol.kediatr.Mediator
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContainExactlyInAnyOrder
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldNotContain
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.NoSuchBeanDefinitionException
import org.springframework.beans.factory.support.DefaultListableBeanFactory
import org.springframework.mock.web.MockHttpServletRequest
import org.springframework.mock.web.MockHttpServletResponse
import org.springframework.security.authentication.BadCredentialsException
import org.springframework.security.authentication.InsufficientAuthenticationException
import org.springframework.security.authentication.LockedException
import org.springframework.security.authentication.TestingAuthenticationToken
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken

class SecurityUnitsTest {
    private val bridge = FakeMediatorBridge()
    private val provider = AdminAuthenticationProvider(bridge)

    private fun token(user: String? = "admin", password: String? = "pw") = UsernamePasswordAuthenticationToken.unauthenticated(user, password)

    @Test
    fun `a Right becomes an authenticated token with ROLE_ authorities and no credentials`() {
        bridge.authenticate = { AuthenticatedAdmin("admin", setOf("CATALOG_ADMIN", "PRICING_APPROVER")).right() }
        val result = provider.authenticate(token())
        result.isAuthenticated shouldBe true
        result.name shouldBe "admin"
        result.credentials shouldBe null
        result.authorities.map { it.authority }.shouldContainExactlyInAnyOrder("ROLE_CATALOG_ADMIN", "ROLE_PRICING_APPROVER")
        bridge.sent shouldBe listOf(AuthenticateAdminCommand("admin", "pw"))
    }

    @Test
    fun `an invalid Left becomes BadCredentialsException without the internal message`() {
        bridge.authenticate = { AppError.Invalid(ADMIN_INVALID_MESSAGE).left() }
        val e = shouldThrow<BadCredentialsException> { provider.authenticate(token()) }
        e.message!! shouldNotContain "pw"
    }

    @Test
    fun `the lockout error becomes LockedException with the lockout message`() {
        bridge.authenticate = { AppError.Invalid(ADMIN_LOCKED_MESSAGE).left() }
        shouldThrow<LockedException> { provider.authenticate(token()) }.message shouldBe ADMIN_LOCKED_MESSAGE
    }

    @Test
    fun `null principal and credentials are sent as empty strings`() {
        provider.supports(UsernamePasswordAuthenticationToken::class.java) shouldBe true
        runCatching { provider.authenticate(token(null, null)) }
        bridge.sent shouldBe listOf(AuthenticateAdminCommand("", ""))
    }

    @Test
    fun `only username password tokens are supported`() {
        provider.supports(TestingAuthenticationToken::class.java) shouldBe false
    }

    @Test
    fun `the mediator is resolved lazily so the bean can be built without it`() {
        val real = MediatorBridge(DefaultListableBeanFactory().getBeanProvider(Mediator::class.java))
        shouldThrow<NoSuchBeanDefinitionException> { real.send(RecordAdminLogoutCommand("admin")) }
    }

    @Test
    fun `entry point redirects browsers and answers htmx with 401 and HX-Redirect`() {
        val entryPoint = HtmxAwareEntryPoint("/admin/login")
        val browser = MockHttpServletResponse()
        entryPoint.commence(MockHttpServletRequest("GET", "/admin"), browser, InsufficientAuthenticationException("x"))
        browser.status shouldBe 302
        browser.getHeader("Location")!!.endsWith("/admin/login") shouldBe true
        browser.getHeader("HX-Redirect") shouldBe null

        val htmx = MockHttpServletResponse()
        entryPoint.commence(MockHttpServletRequest("GET", "/admin").apply { addHeader("HX-Request", "true") }, htmx, InsufficientAuthenticationException("x"))
        htmx.status shouldBe 401
        htmx.getHeader("HX-Redirect") shouldBe "/admin/login"
        htmx.getHeader("Location") shouldBe null
    }

    @Test
    fun `only the exact value true counts as htmx`() {
        val request = MockHttpServletRequest().apply { addHeader("HX-Request", "false") }
        HtmxAwareEntryPoint.isHtmx(request) shouldBe false
        HtmxAwareEntryPoint.isHtmx(MockHttpServletRequest()) shouldBe false
    }

    @Test
    fun `failure handler maps locked to locked and everything else to error and honours the context path`() {
        val handler = AdminLoginFailureHandler("/admin/login")
        val locked = MockHttpServletResponse()
        handler.onAuthenticationFailure(MockHttpServletRequest(), locked, LockedException("x"))
        locked.getHeader("Location") shouldBe "/admin/login?locked"
        val bad = MockHttpServletResponse()
        handler.onAuthenticationFailure(MockHttpServletRequest(), bad, BadCredentialsException("x"))
        bad.getHeader("Location") shouldBe "/admin/login?error"
        val withContext = MockHttpServletResponse()
        handler.onAuthenticationFailure(MockHttpServletRequest().apply { contextPath = "/store" }, withContext, BadCredentialsException("x"))
        withContext.getHeader("Location") shouldBe "/store/admin/login?error"
    }

    @Test
    fun `invalid session strategy clears the cookie and redirects with expired`() {
        val strategy = AdminInvalidSessionStrategy("TATUDAKI_SESSION", "/admin/login", HtmxAwareEntryPoint("/admin/login"))
        val response = MockHttpServletResponse()
        strategy.onInvalidSessionDetected(MockHttpServletRequest("GET", "/admin"), response)
        response.status shouldBe 302
        response.getHeader("Location") shouldBe "/admin/login?expired"
        response.getCookie("TATUDAKI_SESSION")!!.maxAge shouldBe 0
    }

    @Test
    fun `invalid session strategy answers htmx with 401`() {
        val strategy = AdminInvalidSessionStrategy("TATUDAKI_SESSION", "/admin/login", HtmxAwareEntryPoint("/admin/login"))
        val response = MockHttpServletResponse()
        strategy.onInvalidSessionDetected(MockHttpServletRequest("GET", "/admin").apply { addHeader("HX-Request", "true") }, response)
        response.status shouldBe 401
        response.getHeader("HX-Redirect") shouldBe "/admin/login"
    }

    @Test
    fun `logout handler dispatches one command for the authenticated name and ignores anonymous calls`() {
        val handler = AdminLogoutAuditHandler(bridge)
        handler.logout(MockHttpServletRequest(), MockHttpServletResponse(), TestingAuthenticationToken("admin", null))
        bridge.sent shouldBe listOf(RecordAdminLogoutCommand("admin"))
        handler.logout(MockHttpServletRequest(), MockHttpServletResponse(), null)
        bridge.sent.size shouldBe 1
    }

    @Test
    fun `logout handler swallows a Left so the logout still completes`() {
        bridge.logout = { AppError.Invalid("down").left() }
        AdminLogoutAuditHandler(bridge).logout(MockHttpServletRequest(), MockHttpServletResponse(), TestingAuthenticationToken("admin", null))
        bridge.sent.size shouldBe 1
    }
}
