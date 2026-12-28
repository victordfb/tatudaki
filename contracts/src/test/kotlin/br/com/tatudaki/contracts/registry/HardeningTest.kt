package br.com.tatudaki.contracts.registry

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.io.ByteArrayOutputStream
import java.io.PrintStream
import java.nio.file.Path
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

class HardeningTest {
    private val closeables = mutableListOf<AutoCloseable>()
    private val protoDir: Path = Path.of("proto").toAbsolutePath()
    private val payload = SchemaPayload("syntax = \"proto3\";", emptyList())

    private class Result(val code: Int, val out: String, val err: String)

    @AfterEach
    fun cleanUp() = closeables.forEach { it.close() }

    private fun fake(rawBody: ((String, String) -> String?)? = null, requiredToken: String? = null): FakeRegistry {
        val registry = FakeRegistry(requiredToken = requiredToken, rawBody = rawBody)
        closeables += registry
        return registry
    }

    private fun run(registry: FakeRegistry, env: Map<String, String>): Result {
        val out = ByteArrayOutputStream()
        val err = ByteArrayOutputStream()
        val args = listOf("--proto-dir=$protoDir", "--registry-url=${registry.baseUrl}")
        val code = Main.run(args, env, PrintStream(out, true, "UTF-8"), PrintStream(err, true, "UTF-8"))
        return Result(code, out.toString("UTF-8"), err.toString("UTF-8"))
    }

    private fun tokenEnv(token: String) = mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to token)

    private fun registry(body: String, only: (String, String) -> Boolean): FakeRegistry =
        fake({ method, path -> if (only(method, path)) body else null })

    private fun client(registry: FakeRegistry) = HttpRegistryClient(registry.baseUrl, null)

    private fun refused(block: () -> Unit): RegistryException = shouldThrow<RegistryException> { block() }

    private fun latestBody(extra: String) =
        """{"subject":"s","id":7,"version":3,"schema":"x"$extra}"""

    @Test
    fun `latest parses the references of the stored version`() {
        val body = latestBody(
            ""","references":[{"name":"a.proto","subject":"a.proto","version":2},""" +
                """{"name":"b.proto","subject":"b.proto","version":5}]""",
        )
        val registry = registry(body) { method, path -> method == "GET" && path.endsWith("/versions/latest") }
        val latest = client(registry).latest("s")!!
        latest.id shouldBe 7
        latest.version shouldBe 3
        latest.references shouldBe listOf(SchemaRef("a.proto", "a.proto", 2), SchemaRef("b.proto", "b.proto", 5))
    }

    @Test
    fun `latest treats absent references as empty`() {
        val registry = registry(latestBody("")) { method, path -> method == "GET" && path.endsWith("/versions/latest") }
        client(registry).latest("s")!!.references shouldBe emptyList()
    }

    @Test
    fun `a token with a trailing newline is trimmed and sent`() {
        val registry = fake(requiredToken = "tok")
        val result = run(registry, tokenEnv("tok\n"))
        result.code shouldBe 0
        registry.requests.forEach { it.authorization shouldBe "Bearer tok" }
        result.out shouldNotContain "tok\n"
        result.err shouldNotContain "tok"
    }

    @Test
    fun `a token with surrounding whitespace and CRLF is trimmed`() {
        val registry = fake(requiredToken = "tok")
        run(registry, tokenEnv("  tok\r\n")).code shouldBe 0
    }

    @Test
    fun `a token with an embedded control character or whitespace is a config error without the token`() {
        listOf("a\nb", "a b", "a\u0001b", "a\tb", "sec ret\u0000x").forEach { token ->
            val registry = fake()
            val result = run(registry, tokenEnv(token))
            (token to result.code) shouldBe (token to 1)
            result.err shouldContain "registerSchemas:"
            result.err shouldContain "TATUDAKI_SCHEMA_REGISTRY_TOKEN"
            result.err shouldNotContain token
            result.out shouldNotContain token
            registry.requests.size shouldBe 0
        }
    }

    @Test
    fun `parse throws ConfigException whose message omits the token`() {
        val failure = shouldThrow<ConfigException> {
            Main.parse(listOf("--proto-dir=$protoDir"), tokenEnv("topsecret\nvalue"))
        }
        failure.message!! shouldNotContain "topsecret"
    }

    @Test
    fun `a whitespace-only token behaves as no token`() {
        val registry = fake()
        val result = run(registry, tokenEnv(" \n\t "))
        result.code shouldBe 0
        registry.requests.forEach { it.authorization shouldBe null }
        Main.parse(listOf("--proto-dir=$protoDir"), tokenEnv(" \n ")).token shouldBe null
        Main.parse(listOf("--proto-dir=$protoDir"), tokenEnv("")).token shouldBe null
    }

    @Test
    fun `a client built with a token that breaks header building fails without the token`() {
        val registry = fake()
        val bad = HttpRegistryClient(registry.baseUrl, "bad\nvalue")
        val calls = listOf<() -> Any?>(
            { bad.subjects() },
            { bad.latest("s") },
            { bad.setCompatibility("s", "BACKWARD") },
            { bad.checkCompatibility("s", payload) },
            { bad.register("s", payload) },
        )
        calls.forEach { call ->
            val failure = refused { call() }
            failure.message!! shouldNotContain "bad"
            failure.message!! shouldNotContain "value"
            failure.message!! shouldNotContain "Bearer"
        }
        registry.requests.size shouldBe 0
    }

    @Test
    fun `a 200 with a non-JSON body is a RegistryException for subjects`() {
        val client = client(registry("<html>oops", { _, p -> p == "/subjects" }))
        refused { client.subjects() }.message!! shouldContain "not JSON"
    }

    @Test
    fun `a 200 with a non-JSON body is a RegistryException for latest`() {
        val client = client(registry("not json at all", { m, p -> m == "GET" && p.endsWith("/versions/latest") }))
        refused { client.latest("s") }.message!! shouldContain "not JSON"
    }

    @Test
    fun `a 200 with a non-JSON body is a RegistryException for checkCompatibility`() {
        val client = client(registry("}{", { _, p -> p.startsWith("/compatibility/") }))
        refused { client.checkCompatibility("s", payload) }.message!! shouldContain "not JSON"
    }

    @Test
    fun `a 200 with a non-JSON body is a RegistryException for register`() {
        val client = client(registry("<<<", { m, p -> m == "POST" && p == "/subjects/s/versions" }))
        refused { client.register("s", payload) }.message!! shouldContain "not JSON"
    }

    @Test
    fun `an empty 200 body is a RegistryException`() {
        val client = client(registry("", { _, p -> p == "/subjects" }))
        refused { client.subjects() }.message!! shouldContain "not JSON"
    }

    @Test
    fun `a non-JSON body through Main exits 1 without a stack trace`() {
        val registry = registry("garbage", { _, p -> p == "/subjects/tatudaki.purchase-requests-value/versions/latest" })
        val result = run(registry, tokenEnv("tok"))
        result.code shouldBe 1
        result.err shouldContain "registerSchemas:"
        result.err shouldNotContain "Exception"
        result.err shouldNotContain "\tat "
        result.err shouldNotContain "tok"
    }

    @Test
    fun `latest JSON missing id or version is a RegistryException`() {
        listOf("""{"version":1,"schema":"x"}""", """{"id":1,"schema":"x"}""", "{}").forEach { body ->
            val client = client(registry(body, { m, p -> m == "GET" && p.endsWith("/versions/latest") }))
            val failure = refused { client.latest("s") }
            (body to failure.message!!.contains("valid")) shouldBe (body to true)
        }
    }

    @Test
    fun `latest JSON with non-integer id or version is a RegistryException`() {
        listOf(
            """{"id":"abc","version":1}""",
            """{"id":1,"version":"x"}""",
            """{"id":null,"version":1}""",
            """{"id":1,"version":[1]}""",
            """{"id":1,"version":{"a":1}}""",
            """{"id":3000000000,"version":1}""",
        ).forEach { body ->
            val client = client(registry(body, { m, p -> m == "GET" && p.endsWith("/versions/latest") }))
            val failure = refused { client.latest("s") }
            (body to failure.message!!.contains("valid")) shouldBe (body to true)
        }
    }

    @Test
    fun `a fractional id is a RegistryException`() {
        val client = client(registry("""{"id":1.5,"version":1}""", { m, p -> m == "GET" && p.endsWith("/latest") }))
        refused { client.latest("s") }
    }

    @Test
    fun `register response missing id or with a non-integer id is a RegistryException`() {
        listOf("{}", """{"id":"abc"}""", """{"id":null}""", """{"id":true}""").forEach { body ->
            val client = client(registry(body, { m, p -> m == "POST" && p == "/subjects/s/versions" }))
            val failure = refused { client.register("s", payload) }
            (body to failure.message!!.contains("valid id")) shouldBe (body to true)
        }
    }

    @Test
    fun `register whose follow-up latest lacks a version is a RegistryException`() {
        val registry = fake({ m, p ->
            when {
                m == "POST" && p == "/subjects/s/versions" -> """{"id":7}"""
                m == "GET" && p.endsWith("/versions/latest") -> """{"id":7,"schema":"x"}"""
                else -> null
            }
        })
        val failure = refused { HttpRegistryClient(registry.baseUrl, null).register("s", payload) }
        failure.message!! shouldContain "valid version"
    }

    @Test
    fun `checkUrl accepts the IPv6 loopback and still refuses other hosts`() {
        Main.checkUrl("http://[::1]:8080/x")
        Main.checkUrl("http://[::1]/")
        listOf("http://example.com", "http://[2001:db8::1]", "http://[2001:db8::1]:8080/x", "http://[::2]/")
            .forEach { url ->
                val failure = shouldThrow<ConfigException> { Main.checkUrl(url) }
                (url to failure.message!!.contains("https")) shouldBe (url to true)
            }
    }
}
