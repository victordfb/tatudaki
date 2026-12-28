package br.com.tatudaki.contracts.registry

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainExactlyInAnyOrder
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import io.kotest.matchers.string.shouldContain
import io.kotest.matchers.string.shouldNotContain
import java.io.ByteArrayOutputStream
import java.io.PrintStream
import java.nio.file.Files
import java.nio.file.Path
import java.security.MessageDigest
import org.junit.jupiter.api.AfterEach
import org.junit.jupiter.api.Test

class RegistrarTest {
    private val closeables = mutableListOf<AutoCloseable>()
    private val protoDir: Path = Path.of("proto").toAbsolutePath()

    private val topicSubjects = listOf(
        "tatudaki.purchase-requests-value",
        "tatudaki.quote-requests-value",
        "tatudaki.cava.buy-plans-value",
        "tatudaki.cava.quotes-value",
        "tatudaki.cava.purchases-recorded-value",
    )
    private val v1 = "tatudaki/contracts/v1"
    private val referenceSubjects = listOf(
        "$v1/envelope.proto",
        "$v1/product.proto",
        "$v1/plan.proto",
    )

    private class Result(val code: Int, val out: String, val err: String)

    @AfterEach
    fun cleanUp() = closeables.forEach { it.close() }

    private fun fake(
        requiredToken: String? = null,
        incompatibility: (String, String) -> String? = { _, _ -> null },
        incompatibleAs409: Boolean = false,
        configRefused: (String) -> Boolean = { false },
        failRegisterOf: (String) -> Boolean = { false },
        alwaysStatus: Int? = null,
        refuseRegisterOf: (String, String) -> String? = { _, _ -> null },
    ): FakeRegistry {
        val registry = FakeRegistry(
            requiredToken, incompatibility, incompatibleAs409, configRefused, failRegisterOf, alwaysStatus,
            refuseRegisterOf = refuseRegisterOf,
        )
        closeables += registry
        return registry
    }

    private fun run(
        args: List<String>,
        env: Map<String, String> = emptyMap(),
        factory: (String, String?) -> RegistryClient = ::HttpRegistryClient,
    ): Result {
        val out = ByteArrayOutputStream()
        val err = ByteArrayOutputStream()
        val code = Main.run(args, env, PrintStream(out, true, "UTF-8"), PrintStream(err, true, "UTF-8"), factory)
        return Result(code, out.toString("UTF-8"), err.toString("UTF-8"))
    }

    private fun register(
        registry: FakeRegistry,
        dir: Path = protoDir,
        env: Map<String, String> = emptyMap(),
    ): Result = run(listOf("--proto-dir=$dir", "--registry-url=${registry.baseUrl}"), env)

    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }

    private fun protoCopy(edit: (Path) -> Unit): Path {
        val dir = Files.createTempDirectory("tatudaki-proto")
        Files.walk(protoDir).use { stream ->
            stream.forEach {
                val target = dir.resolve(protoDir.relativize(it).toString())
                if (Files.isDirectory(it)) Files.createDirectories(target) else Files.copy(it, target)
            }
        }
        edit(dir)
        return dir
    }

    private fun Path.rewrite(file: String, change: (String) -> String) {
        val path = resolve("$v1/$file")
        Files.writeString(path, change(Files.readString(path)))
    }

    @Test
    fun `AC1_1 fresh registry gets exactly the 5 subjects plus the reference subjects at version 1`() {
        val registry = fake()
        val result = register(registry)
        result.code shouldBe 0
        registry.subjects shouldContainExactlyInAnyOrder topicSubjects + referenceSubjects
        topicSubjects.forEach { registry.versionsOf(it).map { v -> v.version } shouldContainExactly listOf(1) }
        result.out shouldContain "tatudaki.cava.buy-plans-value"
    }

    @Test
    fun `AC1_2 running again changes nothing`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val before = registry.snapshot()
        val idsBefore = registry.subjects.associateWith { registry.latestOf(it)!!.id }
        val second = register(registry)
        second.code shouldBe 0
        registry.snapshot() shouldBe before
        registry.subjects.associateWith { registry.latestOf(it)!!.id } shouldBe idsBefore
        before.values.toSet() shouldBe setOf(1)
        second.out shouldContain "tatudaki.cava.buy-plans-value id=${idsBefore.getValue("tatudaki.cava.buy-plans-value")} version=1"
    }

    @Test
    fun `AC1_4 the schema sent is the proto source of the message file with type PROTOBUF`() {
        val registry = fake()
        register(registry).code shouldBe 0
        Topics.all.forEach {
            val stored = registry.latestOf(it.subject)!!
            stored.schemaType shouldBe "PROTOBUF"
            stored.schema shouldBe Files.readString(protoDir.resolve(it.protoFile))
        }
        registry.latestOf("$v1/envelope.proto")!!.schema shouldBe Files.readString(protoDir.resolve("$v1/envelope.proto"))
        registry.latestOf("google/protobuf/timestamp.proto") shouldBe null
    }

    @Test
    fun `AC2_1 BACKWARD_TRANSITIVE is set on each of the 5 subjects and on the references`() {
        val registry = fake()
        register(registry).code shouldBe 0
        (topicSubjects + referenceSubjects).forEach { registry.configs[it] shouldBe "BACKWARD_TRANSITIVE" }
    }

    @Test
    fun `AC3_1 reference subjects are registered before every file that imports them`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val order = registry.registrationOrder
        order.toSet().size shouldBe order.size
        order.size shouldBe 8
        fun before(a: String, b: String) = (order.indexOf(a) in 0 until order.indexOf(b)) shouldBe true
        before("$v1/product.proto", "$v1/plan.proto")
        before("$v1/envelope.proto", "tatudaki.purchase-requests-value")
        before("$v1/product.proto", "tatudaki.purchase-requests-value")
        before("$v1/product.proto", "tatudaki.quote-requests-value")
        before("$v1/plan.proto", "tatudaki.cava.buy-plans-value")
        before("$v1/plan.proto", "tatudaki.cava.quotes-value")
        before("$v1/envelope.proto", "tatudaki.cava.purchases-recorded-value")
        order.take(2).toSet() shouldBe setOf("$v1/envelope.proto", "$v1/product.proto")
    }

    @Test
    fun `AC3_1 topic subjects pass their imports as references named by import path with the registered version`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val buyPlan = registry.latestOf("tatudaki.cava.buy-plans-value")!!
        buyPlan.references.map { it.name } shouldContainExactlyInAnyOrder
            listOf("$v1/envelope.proto", "$v1/plan.proto")
        buyPlan.references.forEach {
            it.subject shouldBe it.name
            it.version shouldBe registry.latestOf(it.name)!!.version
        }
        registry.latestOf("$v1/envelope.proto")!!.references.shouldBeEmpty()
        registry.latestOf("$v1/plan.proto")!!.references.map { it.name } shouldContainExactly listOf("$v1/product.proto")
    }

    private fun refuseWhen(subject: String, marker: String, reason: String): (String, String) -> String? =
        { s, schema -> if (s == subject && schema.contains(marker)) reason else null }

    private fun compatChecks(registry: FakeRegistry) = registry.requests.filter { it.path.contains("/compatibility/") }

    private fun posts(registry: FakeRegistry) =
        registry.requests.filter { it.method == "POST" && it.path.endsWith("/versions") }

    @Test
    fun `AC2_3 a refused change names subject and reason, exits non-zero and registers nothing`() {
        val registry = fake(refuseRegisterOf = { subject, schema ->
            if (subject == "tatudaki.cava.buy-plans-value" && !schema.contains("string pay_now = 9;")) {
                "field pay_now (9) was removed"
            } else {
                null
            }
        })
        register(registry).code shouldBe 0
        val before = registry.snapshot()
        val broken = protoCopy { it.rewrite("buy_plan.proto") { text -> text.replace("string pay_now = 9;", "") } }
        val result = register(registry, broken)
        result.code shouldNotBe 0
        result.err shouldContain "registry refused tatudaki.cava.buy-plans-value"
        result.err shouldContain "error_code 40901"
        result.err shouldContain "field pay_now (9) was removed"
        result.err shouldContain "registered before the failure: none; re-run is idempotent"
        registry.snapshot() shouldBe before
    }

    @Test
    fun `AC2_2 a refusal on one subject stops the run, earlier changes stay registered and are listed`() {
        val registry = fake(refuseRegisterOf = refuseWhen("tatudaki.cava.buy-plans-value", "MARK", "removed"))
        register(registry).code shouldBe 0
        val dir = protoCopy {
            it.rewrite("buy_plan.proto") { text -> text + "\n// MARK\n" }
            it.rewrite("envelope.proto") { text -> text + "\n// harmless trailing comment\n" }
            it.rewrite("quote.proto") { text -> text + "\n// harmless quote comment\n" }
        }
        val result = register(registry, dir)
        result.code shouldBe 1
        result.err shouldContain "$v1/envelope.proto v2"
        registry.versionsOf("$v1/envelope.proto").size shouldBe 2
        registry.versionsOf("tatudaki.cava.buy-plans-value").size shouldBe 1
        registry.versionsOf("tatudaki.cava.quotes-value").size shouldBe 1
        registry.versionsOf("tatudaki.cava.purchases-recorded-value").size shouldBe 1
    }

    @Test
    fun `AC2_2 no remote compatibility check is made on the first or the second run`() {
        val registry = fake()
        register(registry).code shouldBe 0
        compatChecks(registry).size shouldBe 0
        register(registry).code shouldBe 0
        compatChecks(registry).size shouldBe 0
    }

    @Test
    fun `AC2_2 the second run makes no POST calls and creates no new versions`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val before = registry.snapshot()
        val ids = registry.subjects.associateWith { registry.latestOf(it)!!.id }
        val mark = registry.requests.size
        register(registry).code shouldBe 0
        registry.requests.drop(mark).filter { it.method == "POST" }.shouldBeEmpty()
        registry.snapshot() shouldBe before
        registry.subjects.associateWith { registry.latestOf(it)!!.id } shouldBe ids
        registry.registrationOrder.size shouldBe 8
    }

    @Test
    fun `AC2_2 registration is leaf-first and stops at the refused subject`() {
        val registry = fake(refuseRegisterOf = refuseWhen("tatudaki.cava.quotes-value", "MARK", "no way"))
        register(registry).code shouldBe 0
        val dir = protoCopy {
            it.rewrite("plan.proto") { text -> text + "\n// compatible plan change\n" }
            it.rewrite("quote.proto") { text -> text + "\n// MARK\n" }
        }
        val result = register(registry, dir)
        result.code shouldBe 1
        val second = registry.registrationOrder.drop(8)
        second.indexOf("$v1/plan.proto") shouldBe 0
        second shouldContain "tatudaki.cava.buy-plans-value"
        second.none { it == "tatudaki.cava.quotes-value" } shouldBe true
        val lastPost = posts(registry).last()
        lastPost.path shouldContain encode("tatudaki.cava.quotes-value")
        compatChecks(registry).size shouldBe 0
    }

    @Test
    fun `a changed topic is registered and a refusal names what was registered before and leaves later ones`() {
        val registry = fake(refuseRegisterOf = refuseWhen("tatudaki.cava.buy-plans-value", "MARK", "incompatible bump"))
        register(registry).code shouldBe 0
        val dir = protoCopy {
            it.rewrite("plan.proto") { text -> text + "\n// compatible plan change\n" }
            it.rewrite("buy_plan.proto") { text -> text + "\n// MARK\n" }
        }
        val result = register(registry, dir)
        result.code shouldBe 1
        result.err shouldContain "registry refused tatudaki.cava.buy-plans-value: error_code 40901: incompatible bump"
        result.err shouldContain "registered before the failure: $v1/plan.proto v2; re-run is idempotent"
        registry.versionsOf("$v1/plan.proto").map { it.version } shouldContainExactly listOf(1, 2)
        registry.versionsOf("tatudaki.cava.buy-plans-value").size shouldBe 1
        registry.versionsOf("tatudaki.cava.quotes-value").size shouldBe 1

        val fixed = protoCopy { it.rewrite("plan.proto") { text -> text + "\n// compatible plan change\n" } }
        val rerun = register(registry, fixed)
        rerun.code shouldBe 0
        registry.versionsOf("$v1/plan.proto").size shouldBe 2
        val after = registry.snapshot()
        val mark = registry.requests.size
        register(registry, fixed).code shouldBe 0
        registry.snapshot() shouldBe after
        registry.requests.drop(mark).filter { it.method == "POST" }.shouldBeEmpty()
    }

    @Test
    fun `a re-run after a failure binds topics to the reference version registered by the failed run`() {
        var broken = false
        val registry = fake(failRegisterOf = { broken && it == "tatudaki.cava.buy-plans-value" })
        register(registry).code shouldBe 0
        val dir = protoCopy { it.rewrite("plan.proto") { text -> text + "\n// compatible plan change\n" } }
        broken = true
        register(registry, dir).code shouldBe 1
        registry.versionsOf("$v1/plan.proto").map { it.version } shouldContainExactly listOf(1, 2)
        broken = false
        register(registry, dir).code shouldBe 0
        listOf("tatudaki.cava.buy-plans-value", "tatudaki.cava.quotes-value").forEach { subject ->
            registry.latestOf(subject)!!.references.single { it.name == "$v1/plan.proto" }.version shouldBe 2
        }
    }

    @Test
    fun `an identical subject whose stored references differ from the latest import versions is re-registered`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val dir = protoCopy { it.rewrite("envelope.proto") { text -> text + "\n// compatible change\n" } }
        val stale = Topics.all.map { it.subject }.filter { subject ->
            registry.latestOf(subject)!!.references.any { it.name == "$v1/envelope.proto" }
        }
        stale.isNotEmpty() shouldBe true
        val mark = registry.requests.size
        register(registry, dir).code shouldBe 0
        stale.forEach { registry.versionsOf(it).size shouldBe 2 }
        val posted = registry.requests.drop(mark).filter { it.method == "POST" && it.path.endsWith("/versions") }
        stale.forEach { subject -> posted.any { it.path.contains(subject) } shouldBe true }
    }

    @Test
    fun `an identical subject whose stored references match the latest import versions is skipped`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val before = registry.snapshot()
        val mark = registry.requests.size
        register(registry).code shouldBe 0
        registry.snapshot() shouldBe before
        registry.requests.drop(mark).filter { it.method == "POST" }.shouldBeEmpty()
    }

    @Test
    fun `a topic whose reference got a new version is re-registered against it`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val dir = protoCopy { it.rewrite("envelope.proto") { text -> text + "\n// compatible change\n" } }
        register(registry, dir).code shouldBe 0
        Topics.all.forEach {
            val first = registry.versionsOf(it.subject).first()
            val importsEnvelope = first.references.any { ref -> ref.name == "$v1/envelope.proto" }
            registry.versionsOf(it.subject).size shouldBe (if (importsEnvelope) 2 else 1)
            if (importsEnvelope) {
                registry.latestOf(it.subject)!!.references.single { ref -> ref.name == "$v1/envelope.proto" }
                    .version shouldBe 2
            }
        }
        registry.versionsOf("$v1/product.proto").size shouldBe 1
    }

    @Test
    fun `config is set after registration and a refusal defers it until the re-run`() {
        var refuse = true
        val registry = fake(
            configRefused = { true },
            refuseRegisterOf = { subject, _ -> if (refuse && subject == "tatudaki.cava.quotes-value") "no" else null },
        )
        register(registry).code shouldBe 1
        val unregistered = (topicSubjects + referenceSubjects).filter { it !in registry.subjects }
        unregistered.isNotEmpty() shouldBe true
        unregistered.forEach { registry.configs[it] shouldBe null }
        registry.configs["tatudaki.cava.quotes-value"] shouldBe null
        refuse = false
        register(registry).code shouldBe 0
        (topicSubjects + referenceSubjects).forEach { registry.configs[it] shouldBe "BACKWARD_TRANSITIVE" }
        registry.snapshot().values.toSet() shouldBe setOf(1)
        val log = registry.requests
        referenceSubjects.forEach { subject ->
            val firstPost = log.indexOfFirst { it.method == "POST" && it.path.contains(encode(subject)) }
            val lastPut = log.indexOfLast { it.method == "PUT" && it.path.contains(encode(subject)) }
            (firstPost >= 0 && lastPut > firstPost) shouldBe true
        }
    }

    @Test
    fun `AC3_2 a changed compatible reference gets version 2 and the topics reference it`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val dir = protoCopy { it.rewrite("envelope.proto") { text -> text + "\n// compatible change\n" } }
        val result = register(registry, dir)
        result.code shouldBe 0
        registry.versionsOf("$v1/envelope.proto").map { it.version } shouldContainExactly listOf(1, 2)
        registry.latestOf("$v1/envelope.proto")!!.schema shouldContain "compatible change"
        listOf("tatudaki.purchase-requests-value", "tatudaki.quote-requests-value", "tatudaki.cava.buy-plans-value")
            .forEach { subject ->
                val ref = registry.latestOf(subject)!!.references.single { it.name == "$v1/envelope.proto" }
                (subject to ref.version) shouldBe (subject to 2)
            }
        registry.versionsOf("$v1/product.proto").size shouldBe 1
        registry.versionsOf("google/protobuf/timestamp.proto").size shouldBe 0
    }

    @Test
    fun `AC3_2 a changed incompatible reference is refused naming the subject and reason, nothing registered`() {
        val registry = fake(refuseRegisterOf = refuseWhen("$v1/product.proto", "INCOMPATIBLE", "product field removed"))
        register(registry).code shouldBe 0
        val before = registry.snapshot()
        val dir = protoCopy { it.rewrite("product.proto") { text -> text + "\n// INCOMPATIBLE\n" } }
        val result = register(registry, dir)
        result.code shouldBe 1
        result.err shouldContain "$v1/product.proto"
        result.err shouldContain "product field removed"
        result.err shouldContain "error_code 40901"
        result.err shouldContain "registered before the failure: none"
        registry.snapshot() shouldBe before
    }

    @Test
    fun `AC3_2 an identical reference creates no new version`() {
        val registry = fake()
        register(registry).code shouldBe 0
        register(registry).code shouldBe 0
        referenceSubjects.forEach { registry.versionsOf(it).size shouldBe 1 }
        topicSubjects.forEach { registry.versionsOf(it).size shouldBe 1 }
    }

    @Test
    fun `an existing topic subject whose reference was dropped is re-registered after its reference`() {
        val registry = fake()
        register(registry).code shouldBe 0
        registry.dropSubject("$v1/plan.proto")
        val mark = registry.requests.size
        val result = register(registry)
        result.code shouldBe 0
        registry.requests.drop(mark).filter { it.path.contains("/compatibility/") }.shouldBeEmpty()
        registry.latestOf("$v1/plan.proto")!!.version shouldBe 1
        val order = registry.registrationOrder.drop(8)
        order.indexOf("$v1/plan.proto") shouldBe 0
        val reposted = posts(registry).drop(8).map { it.path }
        reposted.size shouldBe 1
        listOf("tatudaki.cava.buy-plans-value", "tatudaki.cava.quotes-value").forEach { subject ->
            registry.versionsOf(subject).size shouldBe 1
            registry.latestOf(subject)!!.references.single { ref -> ref.name == "$v1/plan.proto" }.version shouldBe 1
        }
        registry.versionsOf("tatudaki.purchase-requests-value").size shouldBe 1
    }

    @Test
    fun `a fresh registry makes no compatibility check calls`() {
        val registry = fake()
        register(registry).code shouldBe 0
        registry.requests.filter { it.path.contains("/compatibility/") }.shouldBeEmpty()
    }

    @Test
    fun `google protobuf imports never appear in references and are never registered as subjects`() {
        val registry = fake()
        register(registry).code shouldBe 0
        register(registry).code shouldBe 0
        registry.subjects.none { it.startsWith("google/protobuf/") } shouldBe true
        registry.subjects.forEach { subject ->
            registry.versionsOf(subject).forEach { stored ->
                stored.references.none { it.name.startsWith("google/protobuf/") } shouldBe true
            }
        }
        val mapper = com.fasterxml.jackson.databind.ObjectMapper()
        val payloads = registry.requests.filter { it.method == "POST" }
        payloads.size shouldNotBe 0
        payloads.forEach { request ->
            val refs = mapper.readTree(request.body)["references"].map { it["name"].asText() + it["subject"].asText() }
            refs.none { it.contains("google/protobuf") } shouldBe true
        }
        registry.requests.none { it.path.contains(encode("google/protobuf/timestamp.proto")) } shouldBe true
    }

    @Test
    fun `a changed subject is registered with references built from the latest registered versions`() {
        val registry = fake()
        register(registry).code shouldBe 0
        val dir = protoCopy { it.rewrite("envelope.proto") { text -> text + "\n// compatible change\n" } }
        register(registry, dir).code shouldBe 0
        val mapper = com.fasterxml.jackson.databind.ObjectMapper()
        compatChecks(registry).shouldBeEmpty()
        val buyPlanPost = posts(registry).last { it.path.contains(encode("tatudaki.cava.buy-plans-value")) }
        val refs = mapper.readTree(buyPlanPost.body)["references"].map { it["name"].asText() to it["version"].asInt() }
        refs shouldContainExactlyInAnyOrder listOf("$v1/envelope.proto" to 2, "$v1/plan.proto" to 1)
        posts(registry).any { it.path.contains(encode("$v1/envelope.proto")) } shouldBe true
    }

    @Test
    fun `a 422 prints the registry error_code and message and never the token`() {
        val token = "tok-422-secret"
        val registry = fake(alwaysStatus = 422)
        val result = register(registry, env = mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to token))
        result.code shouldBe 1
        result.err shouldContain "HTTP 422"
        result.err shouldContain "error_code 42200"
        result.err shouldContain "forced 422"
        result.err shouldNotContain token
        result.out shouldNotContain token
    }

    @Test
    fun `a 422 on register carries the registry error_code and message from the JSON body`() {
        val token = "tok-422-register"
        val server = stub(422, """{"error_code":42201,"message":"Invalid schema: bad import"}""")
        val client = HttpRegistryClient(server, token)
        val failure = shouldThrow<RegistryException> { client.register("s", SchemaPayload("x", emptyList())) }
        failure.message!! shouldContain "error_code 42201"
        failure.message!! shouldContain "Invalid schema: bad import"
        failure.message!! shouldNotContain token
        failure.message!! shouldNotContain "\"schema\""
    }

    @Test
    fun `a 409 on register includes the registry error_code and message`() {
        val token = "tok-409-register"
        val server = stub(409, """{"error_code":40901,"message":"Schema being registered is incompatible"}""")
        val client = HttpRegistryClient(server, token)
        val failure = shouldThrow<RegistryException> { client.register("s", SchemaPayload("x", emptyList())) }
        failure.message!! shouldContain "error_code 40901"
        failure.message!! shouldContain "Schema being registered is incompatible"
        failure.message!! shouldNotContain token
    }

    @Test
    fun `a 409 on the compatibility check includes the registry error_code and message`() {
        val token = "tok-409-check"
        val server = stub(409, """{"error_code":40901,"message":"field removed"}""")
        val client = HttpRegistryClient(server, token)
        val verdict = client.checkCompatibility("s", SchemaPayload("x", emptyList()))
        val reasons = (verdict as Compatibility.Incompatible).reasons
        reasons shouldContainExactly listOf("error_code 40901: field removed")
        reasons.joinToString() shouldNotContain token
    }

    @Test
    fun `a 409 without a JSON body still reports incompatible without leaking anything`() {
        val server = stub(409, "not json")
        val verdict = HttpRegistryClient(server, "tok-x").checkCompatibility("s", SchemaPayload("x", emptyList()))
        (verdict is Compatibility.Incompatible) shouldBe true
    }

    private fun stub(status: Int, body: String): String {
        val server = com.sun.net.httpserver.HttpServer.create(java.net.InetSocketAddress("127.0.0.1", 0), 0)
        server.createContext("/") {
            it.requestBody.readAllBytes()
            val bytes = body.toByteArray(Charsets.UTF_8)
            it.responseHeaders.add("Content-Type", "application/json")
            it.sendResponseHeaders(status, bytes.size.toLong())
            it.responseBody.use { out -> out.write(bytes) }
        }
        server.start()
        closeables += AutoCloseable { server.stop(0) }
        return "http://127.0.0.1:${server.address.port}"
    }

    @Test
    fun `a config refused before first registration is deferred and set after registering`() {
        val registry = fake(configRefused = { it.endsWith(".proto") })
        val result = register(registry)
        result.code shouldBe 0
        referenceSubjects.forEach { registry.configs[it] shouldBe "BACKWARD_TRANSITIVE" }
        topicSubjects.forEach { registry.configs[it] shouldBe "BACKWARD_TRANSITIVE" }
        referenceSubjects.forEach { subject ->
            val log = registry.requests
            val firstPost = log.indexOfFirst { it.method == "POST" && it.path.contains(encode(subject)) }
            val lastPut = log.indexOfLast { it.method == "PUT" && it.path.contains(encode(subject)) }
            (firstPost >= 0 && lastPut > firstPost) shouldBe true
        }
    }

    @Test
    fun `when every config is refused before registration all are set afterwards`() {
        val registry = fake(configRefused = { true })
        register(registry).code shouldBe 0
        (topicSubjects + referenceSubjects).forEach { registry.configs[it] shouldBe "BACKWARD_TRANSITIVE" }
        register(registry).code shouldBe 0
        registry.snapshot().values.toSet() shouldBe setOf(1)
    }

    @Test
    fun `AC4_1 the URL property wins over the environment variable`() {
        val chosen = fake()
        val ignored = fake()
        val env = mapOf("TATUDAKI_SCHEMA_REGISTRY_URL" to ignored.baseUrl)
        val result = run(listOf("--proto-dir=$protoDir", "--registry-url=${chosen.baseUrl}"), env)
        result.code shouldBe 0
        chosen.subjects.size shouldBe 8
        ignored.requests.shouldBeEmpty()
    }

    @Test
    fun `AC4_1 the environment variable is used when no property is given`() {
        val registry = fake()
        val result = run(listOf("--proto-dir=$protoDir"), mapOf("TATUDAKI_SCHEMA_REGISTRY_URL" to registry.baseUrl))
        result.code shouldBe 0
        registry.subjects.size shouldBe 8
    }

    @Test
    fun `AC4_1 the bearer token comes from the environment, is sent, and is never printed`() {
        val token = "tok-ABC-123-secret"
        val registry = fake(requiredToken = token)
        val result = register(registry, env = mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to token))
        result.code shouldBe 0
        registry.requests.forEach { it.authorization shouldBe "Bearer $token" }
        result.out shouldNotContain token
        result.err shouldNotContain token
    }

    @Test
    fun `no token means no Authorization header`() {
        val registry = fake()
        register(registry).code shouldBe 0
        registry.requests.forEach { it.authorization shouldBe null }
    }

    @Test
    fun `AC4_1 a 500 never leaks the token`() {
        val token = "tok-LEAK-CHECK-999"
        val registry = fake(alwaysStatus = 500)
        val result = register(registry, env = mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to token))
        result.code shouldBe 1
        result.err shouldContain "HTTP 500"
        result.err shouldNotContain token
        result.out shouldNotContain token
        result.err shouldNotContain "Bearer"
    }

    @Test
    fun `a 401 reports rejected credentials without echoing the token`() {
        val token = "tok-WRONG-401"
        val registry = fake(requiredToken = "another-token")
        val result = register(registry, env = mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to token))
        result.code shouldBe 1
        result.err shouldContain "registry rejected the credentials"
        result.err shouldNotContain token
        result.err shouldNotContain "Bearer"
        registry.subjects.shouldBeEmpty()
    }

    @Test
    fun `a 403 is also reported as rejected credentials`() {
        val registry = fake(alwaysStatus = 403)
        val result = register(registry, env = mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to "t0k"))
        result.code shouldBe 1
        result.err shouldContain "registry rejected the credentials"
    }

    @Test
    fun `an unreachable registry fails naming the host only, nothing registered`() {
        val registry = fake()
        val url = registry.baseUrl
        registry.close()
        val result = run(
            listOf("--proto-dir=$protoDir", "--registry-url=$url"),
            mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to "tok-unreach"),
        )
        result.code shouldBe 1
        result.err shouldContain "127.0.0.1"
        result.err shouldContain "unreachable"
        result.err shouldNotContain "tok-unreach"
        result.err shouldNotContain "/apis/ccompat"
    }

    @Test
    fun `a 404 on the base path points at the Confluent-compatible root`() {
        val registry = fake()
        val result = run(listOf("--proto-dir=$protoDir", "--registry-url=${registry.rawUrl}/wrong"))
        result.code shouldBe 1
        result.err shouldContain "/apis/ccompat/v7"
        registry.subjects.shouldBeEmpty()
    }

    @Test
    fun `a 409 from register reports the registry error_code and message per subject`() {
        val registry = fake(refuseRegisterOf = refuseWhen("tatudaki.cava.quotes-value", "MARK", "409 says no"))
        register(registry).code shouldBe 0
        val before = registry.snapshot()
        val dir = protoCopy { it.rewrite("quote.proto") { text -> text + "\n// MARK\n" } }
        val result = register(registry, dir)
        result.code shouldBe 1
        result.err shouldContain "registry refused tatudaki.cava.quotes-value: error_code 40901: 409 says no"
        registry.snapshot() shouldBe before
    }

    @Test
    fun `a failure while registering reports what was registered and a re-run completes it`() {
        var broken = true
        val registry = fake(failRegisterOf = { broken && it == "tatudaki.cava.quotes-value" })
        val first = register(registry)
        first.code shouldBe 1
        first.err shouldContain "registered before the failure"
        first.err shouldContain "re-run is idempotent"
        first.err shouldContain "$v1/envelope.proto v1"
        first.err shouldContain "$v1/plan.proto v1"
        broken = false
        val second = register(registry)
        second.code shouldBe 0
        registry.snapshot().values.toSet() shouldBe setOf(1)
        registry.subjects.size shouldBe 8
    }

    @Test
    fun `AC4_2 without a URL it prints a dry run with the 5 subjects and SHA-256 and makes no call`() {
        val result = run(listOf("--proto-dir=$protoDir"), factory = { _, _ -> error("must not be called") })
        result.code shouldBe 0
        result.out shouldContain "no registry configured: dry run"
        Topics.all.forEach {
            val hash = sha256(Files.readString(protoDir.resolve(it.protoFile)))
            result.out shouldContain "${it.subject}  sha256:$hash"
        }
        result.out.lines().count { it.contains("sha256:") } shouldBe 5
    }

    @Test
    fun `AC4_2 dryRun forces a dry run even with a URL and sends nothing`() {
        val registry = fake()
        val result = run(listOf("--proto-dir=$protoDir", "--registry-url=${registry.baseUrl}", "--dry-run"))
        result.code shouldBe 0
        result.out shouldContain "sha256:"
        registry.requests.shouldBeEmpty()
    }

    @Test
    fun `AC4_2 the dry run still validates the local protos`() {
        val dir = protoCopy { it.rewrite("buy_plan.proto") { text -> text.replace("import \"tatudaki/contracts/v1/plan.proto\";", "import \"tatudaki/contracts/v1/nope.proto\";") } }
        val result = run(listOf("--proto-dir=$dir"))
        result.code shouldBe 1
        result.err shouldContain "tatudaki/contracts/v1/nope.proto"
        result.out shouldNotContain "sha256"
    }

    @Test
    fun `AC4_3 requireRegistry without a URL fails and does not print a dry run`() {
        val result = run(listOf("--proto-dir=$protoDir", "--require-registry"))
        result.code shouldBe 1
        result.err shouldContain "requireRegistry"
        result.out shouldNotContain "dry run"
    }

    @Test
    fun `AC4_3 requireRegistry with a URL registers normally`() {
        val registry = fake()
        val result = run(listOf("--proto-dir=$protoDir", "--registry-url=${registry.baseUrl}", "--require-registry"))
        result.code shouldBe 0
        registry.subjects.size shouldBe 8
    }

    @Test
    fun `AC4_4 plain http to a remote host is rejected before a client or token exists`() {
        var created = false
        val result = run(
            listOf("--proto-dir=$protoDir", "--registry-url=http://example.com/apis/ccompat/v7"),
            mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to "tok-http"),
            factory = { _, _ ->
                created = true
                error("must not be called")
            },
        )
        result.code shouldBe 1
        result.err shouldContain "https"
        result.err shouldNotContain "tok-http"
        created shouldBe false
    }

    @Test
    fun `AC4_4 https is accepted and reaches the client factory`() {
        var seen: Pair<String, String?>? = null
        val result = run(
            listOf("--proto-dir=$protoDir", "--registry-url=https://registry.example.com/apis/ccompat/v7"),
            mapOf("TATUDAKI_SCHEMA_REGISTRY_TOKEN" to "tok-https"),
            factory = { url, token ->
                seen = url to token
                throw RegistryException("stop here")
            },
        )
        result.code shouldBe 1
        seen shouldBe ("https://registry.example.com/apis/ccompat/v7" to "tok-https")
    }

    @Test
    fun `AC4_4 http is accepted for localhost and loopback only`() {
        listOf("http://localhost:8080/x", "http://127.0.0.1:8080/x", "https://example.com")
            .forEach { Main.checkUrl(it) }
        listOf(
            "http://example.com",
            "http://localhost.evil.com/",
            "http://127.0.0.1.evil.com/",
            "http://localhost@evil.com/",
            "http://evil.com/localhost",
            "ftp://localhost/",
            "localhost:8080",
            "not a url",
            "",
        ).forEach { url ->
            val failure = shouldThrow<ConfigException> { Main.checkUrl(url) }
            (url to failure.message!!.contains("https")) shouldBe (url to true)
        }
    }

    @Test
    fun `a missing proto dir argument is a configuration error`() {
        val result = run(emptyList())
        result.code shouldBe 1
        result.err shouldContain "--proto-dir"
    }

    @Test
    fun `Registrar register returns the registered subjects with ids and versions`() {
        val registry = fake()
        val registrar = Registrar(HttpRegistryClient(registry.baseUrl, null), ProtoSources(protoDir))
        val done = registrar.register()
        done.map { it.subject } shouldContainExactlyInAnyOrder topicSubjects + referenceSubjects
        done.forEach {
            it.version shouldBe 1
            it.id shouldBe registry.latestOf(it.subject)!!.id
        }
    }

    @Test
    fun `Registrar throws RegistrarException on a refusal`() {
        val registry = fake(refuseRegisterOf = refuseWhen("tatudaki.cava.quotes-value", "MARK", "no way"))
        val registrar = Registrar(HttpRegistryClient(registry.baseUrl, null), ProtoSources(protoDir))
        registrar.register()
        val dir = protoCopy { it.rewrite("quote.proto") { text -> text + "\n// MARK\n" } }
        val failure = shouldThrow<RegistrarException> {
            Registrar(HttpRegistryClient(registry.baseUrl, null), ProtoSources(dir)).register()
        }
        failure.message!! shouldContain "registry refused tatudaki.cava.quotes-value: error_code 40901: no way"
        failure.message!! shouldContain "registered before the failure: none; re-run is idempotent"
    }

    @Test
    fun `Registrar dryRunListing needs no registry and hashes the schema text`() {
        val listing = Registrar(NoCalls, ProtoSources(protoDir)).dryRunListing()
        listing.size shouldBe 5
        listing.map { it.substringBefore(' ') } shouldContainExactly topicSubjects
    }

    @Test
    fun `non-ASCII schema text is hashed from its UTF-8 bytes`() {
        val dir = protoCopy { it.rewrite("quote.proto") { text -> text + "\n// ação – 日本\n" } }
        val text = Files.readString(dir.resolve("$v1/quote.proto"), Charsets.UTF_8)
        val listing = Registrar(NoCalls, ProtoSources(dir)).dryRunListing()
        listing.single { it.startsWith("tatudaki.cava.quotes-value") } shouldContain sha256(text)
        Registrar.sha256("ação") shouldBe sha256("ação")
        Registrar.sha256("ação") shouldNotBe Registrar.sha256("acao")
    }

    @Test
    fun `non-ASCII schema text is sent to the registry as UTF-8`() {
        val registry = fake()
        val dir = protoCopy { it.rewrite("quote.proto") { text -> text + "\n// ação – 日本\n" } }
        register(registry, dir).code shouldBe 0
        registry.latestOf("tatudaki.cava.quotes-value")!!.schema shouldContain "ação – 日本"
    }

    private fun encode(subject: String) = java.net.URLEncoder.encode(subject, Charsets.UTF_8).replace("+", "%20")

    private object NoCalls : RegistryClient {
        override fun subjects(): List<String> = error("no call expected")

        override fun latest(subject: String): RegisteredSchema? = error("no call expected")

        override fun setCompatibility(subject: String, level: String): Boolean = error("no call expected")

        override fun checkCompatibility(subject: String, payload: SchemaPayload): Compatibility =
            error("no call expected")

        override fun register(subject: String, payload: SchemaPayload): RegisteredSchema = error("no call expected")
    }
}
