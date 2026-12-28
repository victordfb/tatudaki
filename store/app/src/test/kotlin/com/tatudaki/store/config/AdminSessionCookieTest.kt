package com.tatudaki.store.config

import com.tatudaki.store.admin.infrastructure.BCryptHasher
import com.tatudaki.admintest.AdminServerApplication
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.net.URI
import java.net.URLEncoder
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import org.junit.jupiter.api.Test
import org.springframework.boot.test.context.SpringBootTest
import org.springframework.boot.test.web.server.LocalServerPort
import org.springframework.test.context.ActiveProfiles
import org.springframework.test.context.DynamicPropertyRegistry
import org.springframework.test.context.DynamicPropertySource

abstract class AdminServerSupport {
    @LocalServerPort
    var port: Int = 0

    private val client = HttpClient.newBuilder().followRedirects(HttpClient.Redirect.NEVER).build()

    protected fun send(
        method: String,
        path: String,
        cookie: String? = null,
        form: Map<String, String>? = null,
        headers: Map<String, String> = emptyMap(),
    ): HttpResponse<String> {
        val body = form?.entries?.joinToString("&") { "${enc(it.key)}=${enc(it.value)}" }
        val builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:$port$path"))
            .method(method, if (body == null) HttpRequest.BodyPublishers.noBody() else HttpRequest.BodyPublishers.ofString(body))
        if (body != null) builder.header("Content-Type", "application/x-www-form-urlencoded")
        if (cookie != null) builder.header("Cookie", "TATUDAKI_SESSION=$cookie")
        headers.forEach { (k, v) -> builder.header(k, v) }
        return client.send(builder.build(), HttpResponse.BodyHandlers.ofString())
    }

    protected fun enc(value: String): String = URLEncoder.encode(value, Charsets.UTF_8)

    protected fun sessionCookie(response: HttpResponse<*>): String? =
        response.headers().allValues("Set-Cookie").firstOrNull { it.startsWith("TATUDAKI_SESSION=") }

    protected fun cookieValue(setCookie: String): String = setCookie.substringAfter('=').substringBefore(';')

    protected fun csrfOf(html: String): String =
        Regex("""name="_csrf"[^>]*value="([^"]+)"|value="([^"]+)"[^>]*name="_csrf"""").find(html)!!.groupValues.drop(1).first { it.isNotEmpty() }

    protected fun login(): Pair<String, String> {
        val page = send("GET", "/admin/login")
        val before = cookieValue(sessionCookie(page)!!)
        val post = send(
            "POST",
            "/admin/login",
            cookie = before,
            form = mapOf("username" to "admin", "password" to PASSWORD, "_csrf" to csrfOf(page.body())),
        )
        post.statusCode() shouldBe 302
        post.headers().firstValue("Location").get().removePrefix("http://127.0.0.1:$port") shouldBe "/admin"
        return before to cookieValue(sessionCookie(post)!!)
    }

    companion object {
        const val PASSWORD = "correct-horse"

        @JvmStatic
        @DynamicPropertySource
        fun adminProperties(registry: DynamicPropertyRegistry) {
            registry.add("tatudaki.admin.username") { "admin" }
            registry.add("tatudaki.admin.password-hash") { BCryptHasher.hash(PASSWORD) }
        }
    }
}

@SpringBootTest(classes = [AdminServerApplication::class], webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
class AdminSessionCookieTest : AdminServerSupport() {
    @Test
    fun `the login page sets the session cookie HttpOnly SameSite Lax and Secure by default`() {
        val cookie = sessionCookie(send("GET", "/admin/login"))!!
        cookie shouldContain "HttpOnly"
        cookie shouldContain "SameSite=Lax"
        cookie shouldContain "Secure"
        cookie shouldContain "Path=/"
    }

    @Test
    fun `the session id changes on login and the old id is no longer valid`() {
        val (before, after) = login()
        (before == after) shouldBe false
        val shell = send("GET", "/admin", cookie = after)
        shell.statusCode() shouldBe 200
        shell.body() shouldContain "Olá, admin"
        val stale = send("GET", "/admin", cookie = before)
        stale.statusCode() shouldBe 302
        stale.headers().firstValue("Location").get() shouldContain "/admin/login?expired"
    }

    @Test
    fun `a wrong password gets the generic error redirect and no authenticated session`() {
        val page = send("GET", "/admin/login")
        val cookie = cookieValue(sessionCookie(page)!!)
        val post = send("POST", "/admin/login", cookie, mapOf("username" to "admin", "password" to "nope", "_csrf" to csrfOf(page.body())))
        post.statusCode() shouldBe 302
        post.headers().firstValue("Location").get() shouldContain "/admin/login?error"
        send("GET", "/admin", cookie = cookie).statusCode() shouldBe 302
    }

    @Test
    fun `logout over real http needs the token and ends the session`() {
        val (_, session) = login()
        val shell = send("GET", "/admin", cookie = session)
        val withoutToken = send("POST", "/admin/logout", cookie = session, form = emptyMap())
        withoutToken.statusCode() shouldBe 403
        val out = send("POST", "/admin/logout", cookie = session, form = mapOf("_csrf" to csrfOf(shell.body())))
        out.statusCode() shouldBe 302
        out.headers().firstValue("Location").get() shouldContain "/admin/login?logout"
        send("GET", "/admin", cookie = session).statusCode() shouldBe 302
    }

    @Test
    fun `public pages never create a session or set a cookie`() {
        val home = send("GET", "/")
        home.statusCode() shouldBe 200
        home.headers().allValues("Set-Cookie").size shouldBe 0
    }

    @Test
    fun `anonymous htmx gets 401 with HX-Redirect over real http`() {
        val response = send("GET", "/admin", headers = mapOf("HX-Request" to "true"))
        response.statusCode() shouldBe 401
        response.headers().firstValue("HX-Redirect").get() shouldBe "/admin/login"
    }

    @Test
    fun `security headers are present on the admin pages`() {
        val response = send("GET", "/admin/login")
        response.headers().firstValue("X-Frame-Options").get() shouldBe "DENY"
        response.headers().firstValue("X-Content-Type-Options").get() shouldBe "nosniff"
        response.body() shouldNotContain "Exception"
    }

    @Test
    fun `the login page with the error flag shows the generic pt-BR message over real http`() {
        val response = send("GET", "/admin/login?error")
        response.body() shouldContain "Usuário ou senha inválidos."
    }
}

@SpringBootTest(classes = [AdminServerApplication::class], webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("dev")
class AdminSessionCookieDevProfileTest : AdminServerSupport() {
    @Test
    fun `under the dev profile the cookie is not Secure but keeps HttpOnly and SameSite Lax`() {
        val cookie = sessionCookie(send("GET", "/admin/login"))!!
        cookie shouldContain "HttpOnly"
        cookie shouldContain "SameSite=Lax"
        cookie shouldNotContain "Secure"
    }
}
