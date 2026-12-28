package com.tatudaki.store.bff.web.security

import arrow.core.left
import arrow.core.right
import com.tatudaki.store.admin.application.query.AuditEntryView
import com.tatudaki.store.admin.application.query.ListAuditEntriesQuery
import com.tatudaki.store.bff.webtest.FakeBridgeConfiguration
import com.tatudaki.store.bff.webtest.FakeMediatorBridge
import com.tatudaki.store.sharedkernel.application.AppError
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.time.Instant
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import org.springframework.beans.factory.annotation.Autowired
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest
import org.springframework.context.annotation.Import
import org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.user
import org.springframework.test.web.servlet.MockMvc
import org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get

@WebMvcTest(properties = ["spring.web.resources.chain.enabled=true"])
@Import(FakeBridgeConfiguration::class)
class AdminPagesSliceTest {
    @Autowired lateinit var mvc: MockMvc

    @Autowired lateinit var bridge: FakeMediatorBridge

    @BeforeEach
    fun reset() = bridge.reset()

    private fun view(
        at: String = "2026-05-01T12:30:00Z",
        actor: String = "admin",
        action: String = "admin.login",
        subject: String = "admin_session:admin",
        outcome: String = "SUCCESS",
        before: String? = null,
        after: String? = null,
        reason: String? = null,
    ) = AuditEntryView(Instant.parse(at), actor, action, subject, outcome, before, after, reason)

    private fun admin(path: String) = mvc.perform(get(path).with(user("admin").roles("CATALOG_ADMIN"))).andReturn().response

    @Test
    fun `the shell shows the username, the audit link, the logout form with csrf and noindex`() {
        val response = admin("/admin")
        response.status shouldBe 200
        val html = response.contentAsString
        html shouldContain "Olá, admin"
        html shouldContain """href="/admin/audit""""
        html shouldContain "Painel"
        html shouldContain "Auditoria"
        html shouldContain """action="/admin/logout""""
        html shouldContain "Sair"
        html shouldContain """name="_csrf""""
        html shouldContain """<meta name="_csrf""""
        html shouldContain """<meta name="_csrf_header""""
        html shouldContain "noindex"
        html shouldNotContain "??"
    }

    @Test
    fun `the htmx header attribute carries the csrf header name and token on the body`() {
        val html = admin("/admin").contentAsString
        html shouldContain "hx-headers="
        html shouldContain "X-CSRF-TOKEN"
    }

    @Test
    fun `the username is html escaped`() {
        val response = mvc.perform(get("/admin").with(user("<b>x</b>").roles("CATALOG_ADMIN"))).andReturn().response
        response.contentAsString shouldNotContain "<b>x</b>"
        response.contentAsString shouldContain "&lt;b&gt;x&lt;/b&gt;"
    }

    @Test
    fun `the audit page queries the default 50 rows and renders them with pt-BR dates`() {
        bridge.audit = { listOf(view(), view(action = "admin.logout", at = "2026-05-02T02:05:00Z", outcome = "FAILURE")).right() }
        val html = admin("/admin/audit").contentAsString
        bridge.sent.filterIsInstance<ListAuditEntriesQuery>() shouldBe listOf(ListAuditEntriesQuery(50))
        html shouldContain "01/05/2026 09:30"
        html shouldContain "01/05/2026 23:05"
        html shouldContain "admin.login"
        html shouldContain "admin.logout"
        html shouldContain "admin_session:admin"
        html shouldContain "FAILURE"
        html shouldContain "Auditoria"
        html shouldNotContain "??"
    }

    @Test
    fun `rows keep the order given by the query`() {
        bridge.audit = { listOf(view(action = "first.row"), view(action = "second.row")).right() }
        val html = admin("/admin/audit").contentAsString
        (html.indexOf("first.row") < html.indexOf("second.row")) shouldBe true
    }

    @Test
    fun `before after and reason are shown inside a details element and markup is escaped`() {
        bridge.audit = {
            listOf(
                view(before = """{"name":"a"}""", after = """{"name":"<script>alert(1)</script>"}""", reason = "<i>why</i>"),
            ).right()
        }
        val html = admin("/admin/audit").contentAsString
        html shouldContain "<details"
        html shouldContain "&lt;script&gt;alert(1)&lt;/script&gt;"
        html shouldNotContain "<script>alert(1)</script>"
        html shouldContain "&lt;i&gt;why&lt;/i&gt;"
        html shouldNotContain "<i>why</i>"
        html shouldContain "Antes"
        html shouldContain "Depois"
        html shouldContain "Motivo"
    }

    @Test
    fun `a row without states or reason has no details element`() {
        bridge.audit = { listOf(view()).right() }
        admin("/admin/audit").contentAsString shouldNotContain "<details"
    }

    @Test
    fun `an empty audit shows the empty message and no table`() {
        val html = admin("/admin/audit").contentAsString
        html shouldContain "Nenhuma ação registrada."
        html shouldNotContain "<table"
    }

    @Test
    fun `an Invalid query result maps to 400 without the internal message`() {
        bridge.audit = { AppError.Invalid("internal limit detail").left() }
        val response = admin("/admin/audit")
        response.status shouldBe 400
        response.contentAsString shouldNotContain "internal limit detail"
    }

    @Test
    fun `the actor in the page comes from the security context only`() {
        val response = mvc.perform(get("/admin").param("username", "evil").with(user("admin").roles("CATALOG_ADMIN"))).andReturn().response
        response.contentAsString shouldContain "Olá, admin"
        response.contentAsString shouldNotContain "evil"
    }
}
