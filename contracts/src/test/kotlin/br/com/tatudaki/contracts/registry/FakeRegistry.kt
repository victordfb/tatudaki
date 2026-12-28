package br.com.tatudaki.contracts.registry

import com.fasterxml.jackson.databind.ObjectMapper
import com.sun.net.httpserver.HttpExchange
import com.sun.net.httpserver.HttpServer
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.URLDecoder
import java.nio.charset.StandardCharsets

internal data class StoredRef(val name: String, val subject: String, val version: Int)

internal data class StoredVersion(
    val id: Int,
    val version: Int,
    val schema: String,
    val schemaType: String,
    val references: List<StoredRef>,
)

internal data class LoggedRequest(
    val method: String,
    val path: String,
    val authorization: String?,
    val body: String,
)

internal class FakeRegistry(
    private val requiredToken: String? = null,
    private val incompatibility: (subject: String, schema: String) -> String? = { _, _ -> null },
    private val incompatibleAs409: Boolean = false,
    private val configRefusedBeforeRegistration: (String) -> Boolean = { false },
    private val failRegisterOf: (String) -> Boolean = { false },
    private val alwaysStatus: Int? = null,
    private val rawBody: ((method: String, path: String) -> String?)? = null,
    private val refuseRegisterOf: (subject: String, schema: String) -> String? = { _, _ -> null },
) : AutoCloseable {
    private val mapper = ObjectMapper()
    private val versions = LinkedHashMap<String, MutableList<StoredVersion>>()
    private var nextId = 100

    val configs = LinkedHashMap<String, String>()
    val requests = mutableListOf<LoggedRequest>()
    val registrationOrder = mutableListOf<String>()

    private val server: HttpServer =
        HttpServer.create(InetSocketAddress(InetAddress.getByName("127.0.0.1"), 0), 0).apply {
            createContext("/") { handle(it) }
            start()
        }

    val baseUrl: String get() = "http://127.0.0.1:${server.address.port}$ROOT"
    val rawUrl: String get() = "http://127.0.0.1:${server.address.port}"
    val subjects: List<String> @Synchronized get() = versions.keys.toList()

    @Synchronized
    fun versionsOf(subject: String): List<StoredVersion> = versions[subject].orEmpty().toList()

    @Synchronized
    fun snapshot(): Map<String, Int> = versions.mapValues { it.value.size }

    @Synchronized
    fun latestOf(subject: String): StoredVersion? = versions[subject]?.lastOrNull()

    @Synchronized
    fun dropSubject(subject: String) {
        versions.remove(subject)
    }

    override fun close() = server.stop(0)

    @Synchronized
    private fun handle(exchange: HttpExchange) {
        val body = exchange.requestBody.readAllBytes().toString(StandardCharsets.UTF_8)
        val method = exchange.requestMethod
        val rawPath = exchange.requestURI.rawPath
        val auth = exchange.requestHeaders.getFirst("Authorization")
        requests += LoggedRequest(method, rawPath, auth, body)
        val (status, payload) = route(method, rawPath, auth, body)
        val bytes = payload.toByteArray(StandardCharsets.UTF_8)
        exchange.responseHeaders.add("Content-Type", "application/vnd.schemaregistry.v1+json")
        exchange.sendResponseHeaders(status, if (bytes.isEmpty()) -1 else bytes.size.toLong())
        if (bytes.isNotEmpty()) exchange.responseBody.use { it.write(bytes) }
        exchange.close()
    }

    private fun route(method: String, rawPath: String, auth: String?, body: String): Pair<Int, String> {
        alwaysStatus?.let { return it to json("error_code" to it * 100, "message" to "forced $it") }
        if (requiredToken != null && auth != "Bearer $requiredToken") {
            return 401 to json("error_code" to 40101, "message" to "unauthorized")
        }
        if (!rawPath.startsWith(ROOT)) return 404 to ""
        val path = rawPath.removePrefix(ROOT)
        rawBody?.invoke(method, path)?.let { return 200 to it }
        return when {
            method == "GET" && path == "/subjects" -> 200 to mapper.writeValueAsString(versions.keys)
            method == "PUT" && path.startsWith("/config/") -> putConfig(decode(path.removePrefix("/config/")), body)
            method == "GET" && path.endsWith("/versions/latest") -> {
                val subject = decode(path.removePrefix("/subjects/").removeSuffix("/versions/latest"))
                latest(subject)
            }
            method == "POST" && path.startsWith("/compatibility/subjects/") -> {
                val rest = path.removePrefix("/compatibility/subjects/").substringBefore('?')
                compatibility(decode(rest.removeSuffix("/versions/latest")), body)
            }
            method == "POST" && path.startsWith("/subjects/") && path.endsWith("/versions") ->
                register(decode(path.removePrefix("/subjects/").removeSuffix("/versions")), body)
            else -> 404 to ""
        }
    }

    private fun putConfig(subject: String, body: String): Pair<Int, String> {
        if (subject !in versions && configRefusedBeforeRegistration(subject)) {
            return 404 to json("error_code" to 40401, "message" to "Subject '$subject' not found.")
        }
        val level = mapper.readTree(body)["compatibility"].asText()
        configs[subject] = level
        return 200 to json("compatibility" to level)
    }

    private fun latest(subject: String): Pair<Int, String> {
        val v = versions[subject]?.lastOrNull()
            ?: return 404 to json("error_code" to 40401, "message" to "Subject '$subject' not found.")
        val node = mapper.createObjectNode()
        node.put("subject", subject).put("id", v.id).put("version", v.version).put("schema", v.schema)
        val refs = node.putArray("references")
        v.references.forEach { refs.addObject().put("name", it.name).put("subject", it.subject).put("version", it.version) }
        return 200 to mapper.writeValueAsString(node)
    }

    private fun compatibility(subject: String, body: String): Pair<Int, String> {
        if (subject !in versions) {
            return 404 to json("error_code" to 40401, "message" to "Subject '$subject' not found.")
        }
        val schema = mapper.readTree(body)["schema"].asText()
        val reason = incompatibility(subject, schema)
        if (reason != null && incompatibleAs409) return 409 to json("error_code" to 409, "message" to reason)
        val node = mapper.createObjectNode()
        node.put("is_compatible", reason == null)
        node.putArray("messages").also { if (reason != null) it.add(reason) }
        return 200 to mapper.writeValueAsString(node)
    }

    private fun register(subject: String, body: String): Pair<Int, String> {
        if (failRegisterOf(subject)) return 500 to json("error_code" to 50001, "message" to "storage failure")
        val node = mapper.readTree(body)
        val schema = node["schema"].asText()
        val refs = node["references"].map {
            StoredRef(it["name"].asText(), it["subject"].asText(), it["version"].asInt())
        }
        val list = versions.getOrPut(subject) { mutableListOf() }
        val same = list.firstOrNull { it.schema == schema && it.references == refs }
        if (same != null) return 200 to json("id" to same.id)
        refuseRegisterOf(subject, schema)?.let {
            if (list.isEmpty()) versions.remove(subject)
            return 409 to json("error_code" to 40901, "message" to it)
        }
        refs.forEach { ref ->
            val known = versions[ref.subject]?.any { it.version == ref.version } == true
            if (!known) {
                return 422 to json("error_code" to 42201, "message" to "unknown reference ${ref.subject}")
            }
        }
        val stored = StoredVersion(nextId++, list.size + 1, schema, node["schemaType"]?.asText() ?: "AVRO", refs)
        list += stored
        registrationOrder += subject
        return 200 to json("id" to stored.id)
    }

    private fun decode(value: String) = URLDecoder.decode(value, StandardCharsets.UTF_8)

    private fun json(vararg pairs: Pair<String, Any>): String = mapper.writeValueAsString(mapOf(*pairs))

    companion object {
        const val ROOT = "/apis/ccompat/v7"
    }
}
