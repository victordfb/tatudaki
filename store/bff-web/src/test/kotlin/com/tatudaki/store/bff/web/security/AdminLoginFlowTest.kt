package com.tatudaki.store.bff.web.security

import com.tatudaki.store.admin.domain.AuditOutcome
import com.tatudaki.store.admin.infrastructure.AdminProperties
import com.tatudaki.store.admin.infrastructure.BCryptHasher
import com.tatudaki.store.bff.webtest.AdminFlowApplication
import com.tatudaki.store.bff.webtest.InMemoryAudit
import com.tatudaki.store.sharedkernel.infrastructure.FakeClock
import ch.qos.logback.classic.Level
import ch.qos.logback.classic.Logger
import ch.qos.logback.classic.spi.ILoggingEvent
import ch.qos.logback.core.read.ListAppender
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.time.Duration
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.slf4j.LoggerFactory
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.mock.web.MockHttpSession
import org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.csrf
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post

@SpringBootTest(classes = [AdminFlowApplication::class], properties = ["tatudaki.admin.username=admin"])
@AutoConfigureMockMvc
class AdminLoginFlowTest {
    @Autowired lateinit var mvc: MockMvc

    @Autowired lateinit var ctx: org.springframework.context.ApplicationContext

    @Autowired lateinit var audit: InMemoryAudit

    @Autowired lateinit var clock: FakeClock

    @Autowired lateinit var properties: AdminProperties

    @BeforeEach
    fun prepare() {
        properties.username = "admin"
        properties.passwordHash = HASH
        audit.entries.clear()
        audit.failOnRecord = null
    }

    private fun login(user: String = "admin", password: String = "correct-horse", session: MockHttpSession = MockHttpSession()) =
        mvc.perform(
            post("/admin/login").session(session).with { it.setRequestedSessionId(session.id); it }.with(csrf())
                .param("username", user).param("password", password),
        ).andReturn().response.getHeader("Location")

    private fun outcomes() = audit.entries.filter { it.action == "admin.login" }.map { it.outcome }

    @Test
    fun `correct credentials sign in and record exactly one SUCCESS`() {
        val session = MockHttpSession()
        login(session = session) shouldBe "/admin"
        outcomes() shouldBe listOf(AuditOutcome.SUCCESS)
        val page = mvc.perform(get("/admin").session(session)).andReturn().response.contentAsString
        page shouldContain "Olá, admin"
    }

    @Test
    fun `one wrong password records exactly one FAILURE`() {
        login(password = "wrong") shouldBe "/admin/login?error"
        outcomes() shouldBe listOf(AuditOutcome.FAILURE)
    }

    @Test
    fun `four wrong passwords do not lock and the correct one then signs in`() {
        repeat(4) { login(password = "wrong") shouldBe "/admin/login?error" }
        login() shouldBe "/admin"
    }

    @Test
    fun `five wrong passwords lock the account with the locked page and the correct password is refused`() {
        repeat(5) { login(password = "wrong") shouldBe "/admin/login?error" }
        login() shouldBe "/admin/login?locked"
        outcomes().last() shouldBe AuditOutcome.DENIED
        outcomes().count { it == AuditOutcome.FAILURE } shouldBe 5
        mvc.perform(get("/admin/login?locked")).andReturn().response.contentAsString shouldContain "Muitas tentativas"
    }

    @Test
    fun `the lock ends after fifteen minutes`() {
        repeat(5) { login(password = "wrong") }
        login() shouldBe "/admin/login?locked"
        clock.advance(Duration.ofMinutes(15))
        login() shouldBe "/admin"
    }

    @Test
    fun `unknown username is a generic failure recorded as anonymous without the typed name`() {
        login(user = "Hunter2", password = "typed-secret") shouldBe "/admin/login?error"
        val entry = audit.entries.single()
        entry.actor shouldBe "anonymous"
        entry.toString() shouldNotContain "Hunter2"
        entry.toString() shouldNotContain "typed-secret"
    }

    @Test
    fun `a missing admin configuration starts fine and every login fails like a wrong password`() {
        properties.username = null
        properties.passwordHash = null
        login() shouldBe "/admin/login?error"
        login(user = "") shouldBe "/admin/login?error"
        outcomes().all { it == AuditOutcome.FAILURE } shouldBe true
    }

    @Test
    fun `no audit entry holds the submitted password`() {
        login(password = "Never-Store-Me-1")
        login(user = "Never-Store-Me-1", password = "Never-Store-Me-1")
        audit.entries.toString() shouldNotContain "Never-Store-Me-1"
        audit.entries.toString() shouldNotContain HASH
    }

    @Test
    fun `no log line at trace level contains the submitted password the typed username or the hash`() {
        val root = LoggerFactory.getLogger(Logger.ROOT_LOGGER_NAME) as Logger
        val appender = ListAppender<ILoggingEvent>().also { it.start() }
        val watched = listOf("org.springframework.security", "com.tatudaki").map { LoggerFactory.getLogger(it) as Logger }
        val previous = watched.map { it.level }
        watched.forEach { it.level = Level.TRACE }
        root.addAppender(appender)
        try {
            login(password = "Log-Leak-Probe-9")
            login(user = "Log-Leak-User-7", password = "Log-Leak-Probe-9")
            login(password = "correct-horse")
        } finally {
            root.detachAppender(appender)
            watched.zip(previous).forEach { (logger, level) -> logger.level = level }
        }
        val text = appender.list.joinToString("\n") { event ->
            event.formattedMessage + " " + (event.throwableProxy?.let { t -> t.message + t.stackTraceElementProxyArray.joinToString { it.stackTraceElement.toString() } } ?: "")
        }
        text shouldNotContain "Log-Leak-Probe-9"
        text shouldNotContain "Log-Leak-User-7"
        text shouldNotContain "correct-horse"
        text shouldNotContain HASH
    }

    @Test
    fun `an audit store failure fails closed and nobody is signed in`() {
        audit.failOnRecord = IllegalStateException("audit down")
        val session = MockHttpSession()
        runCatching { login(session = session) }
        mvc.perform(get("/admin").session(session)).andReturn().response.status shouldBe 302
    }

    @Test
    fun `an over long password is a failure`() {
        login(password = "a".repeat(100)) shouldBe "/admin/login?error"
        outcomes() shouldBe listOf(AuditOutcome.FAILURE)
    }

    @Test
    fun `a plain GET redirected to login is the post login target`() {
        val session = MockHttpSession()
        mvc.perform(get("/admin/audit").session(session)).andReturn().response.status shouldBe 302
        (login(session = session) ?: "") shouldContain "/admin/audit"
    }

    @Test
    fun `an htmx GET redirected to login is not saved as the post login target`() {
        val session = MockHttpSession()
        mvc.perform(get("/admin/audit").session(session).header("HX-Request", "true")).andReturn().response.status shouldBe 401
        login(session = session) shouldBe "/admin"
    }

    @Test
    fun `an XMLHttpRequest GET is not saved as the post login target`() {
        val session = MockHttpSession()
        mvc.perform(get("/admin/audit").session(session).header("X-Requested-With", "XMLHttpRequest")).andReturn()
        login(session = session) shouldBe "/admin"
    }

    @Test
    fun `a later htmx request does not overwrite a saved plain GET target`() {
        val session = MockHttpSession()
        mvc.perform(get("/admin/audit").session(session)).andReturn()
        mvc.perform(get("/admin/other").session(session).header("HX-Request", "true")).andReturn()
        val target = login(session = session) ?: ""
        target shouldContain "/admin/audit"
        target shouldNotContain "other"
    }

    @Test
    fun `exactly one authentication provider is reachable and one dispatch happens per failed attempt`() {
        val manager = ctx.getBean(org.springframework.security.authentication.AuthenticationManager::class.java)
        ((manager as org.springframework.security.authentication.ProviderManager).providers.size) shouldBe 1
        login(password = "wrong")
        outcomes() shouldBe listOf(AuditOutcome.FAILURE)
    }

    @Test
    fun `logout after login is audited with the real handler and the session is gone`() {
        val session = MockHttpSession()
        login(session = session)
        val result = mvc.perform(
            post("/admin/logout").session(session).with { it.setRequestedSessionId(session.id); it }.with(csrf()),
        ).andReturn()
        result.response.getHeader("Location") shouldBe "/admin/login?logout"
        audit.entries.map { it.action } shouldBe listOf("admin.login", "admin.logout")
        audit.entries.last().actor shouldBe "admin"
        audit.entries.last().outcome shouldBe AuditOutcome.SUCCESS
        mvc.perform(get("/admin/audit").session(session)).andReturn().response.status shouldBe 302
    }

    @Test
    fun `the audit page lists the recorded login through the real query handler`() {
        val session = MockHttpSession()
        login(session = session)
        val page = mvc.perform(get("/admin/audit").session(session)).andReturn().response
        page.status shouldBe 200
        page.contentAsString shouldContain "admin.login"
    }

    companion object {
        private val HASH = BCryptHasher.hash("correct-horse")
    }
}
