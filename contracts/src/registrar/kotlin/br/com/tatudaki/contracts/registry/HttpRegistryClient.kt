package br.com.tatudaki.contracts.registry

import com.fasterxml.jackson.databind.JsonNode
import com.fasterxml.jackson.databind.ObjectMapper
import java.io.IOException
import java.net.URI
import java.net.URLEncoder
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.net.http.HttpTimeoutException
import java.nio.charset.StandardCharsets
import java.time.Duration

class HttpRegistryClient(baseUrl: String, private val token: String?) : RegistryClient {
    private val base = baseUrl.trimEnd('/')
    private val host = URI.create(base).host
    private val mapper = ObjectMapper()
    private val http = HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(10)).build()

    override fun subjects(): List<String> {
        val response = send("GET", "/subjects", null)
        ensure(response, "list subjects")
        return json(response).map { it.asText() }
    }

    override fun latest(subject: String): RegisteredSchema? {
        val response = send("GET", "/subjects/${enc(subject)}/versions/latest", null)
        if (response.statusCode() == 404 && isSubjectMissing(response)) return null
        ensure(response, "read the latest version of $subject")
        val node = json(response)
        val references = node["references"]?.filter { it.isObject }?.map {
            SchemaRef(it["name"]?.asText().orEmpty(), it["subject"]?.asText().orEmpty(), it["version"]?.asInt() ?: 0)
        }.orEmpty()
        return RegisteredSchema(
            intField(node, "id"),
            intField(node, "version"),
            node["schema"]?.asText().orEmpty(),
            references,
        )
    }

    override fun setCompatibility(subject: String, level: String): Boolean {
        val response = send("PUT", "/config/${enc(subject)}", mapper.writeValueAsString(mapOf("compatibility" to level)))
        if (response.statusCode() == 404 && isSubjectMissing(response)) return false
        ensure(response, "set compatibility of $subject")
        return true
    }

    override fun checkCompatibility(subject: String, payload: SchemaPayload): Compatibility {
        val path = "/compatibility/subjects/${enc(subject)}/versions/latest?verbose=true"
        val response = send("POST", path, body(payload))
        if (response.statusCode() == 404 && isSubjectMissing(response)) return Compatibility.Compatible
        if (response.statusCode() == 409) return Compatibility.Incompatible(listOf(detail(response)))
        ensure(response, "check compatibility of $subject")
        val node = json(response)
        if (node["is_compatible"]?.asBoolean() == true) return Compatibility.Compatible
        val reasons = node["messages"]?.map { it.asText() }.orEmpty().ifEmpty { listOf("incompatible") }
        return Compatibility.Incompatible(reasons)
    }

    override fun register(subject: String, payload: SchemaPayload): RegisteredSchema {
        val response = send("POST", "/subjects/${enc(subject)}/versions", body(payload))
        if (response.statusCode() == 409) {
            throw RegistryException("registry refused $subject: ${detail(response)}")
        }
        ensure(response, "register $subject")
        val id = intField(json(response), "id")
        val stored = latest(subject) ?: throw RegistryException("$subject not found after registering it")
        return RegisteredSchema(id, stored.version, stored.schema, stored.references)
    }

    private fun body(payload: SchemaPayload): String {
        val node = mapper.createObjectNode()
        node.put("schemaType", "PROTOBUF")
        node.put("schema", payload.schema)
        val refs = node.putArray("references")
        payload.references.forEach {
            refs.addObject().put("name", it.name).put("subject", it.subject).put("version", it.version)
        }
        return mapper.writeValueAsString(node)
    }

    private fun send(method: String, path: String, body: String?): HttpResponse<String> {
        val publisher = if (body == null) HttpRequest.BodyPublishers.noBody() else HttpRequest.BodyPublishers.ofString(body)
        val request = try {
            val builder = HttpRequest.newBuilder(URI.create(base + path))
                .timeout(Duration.ofSeconds(30))
                .header("Accept", "application/vnd.schemaregistry.v1+json, application/json")
                .method(method, publisher)
            if (body != null) builder.header("Content-Type", "application/vnd.schemaregistry.v1+json")
            if (!token.isNullOrBlank()) builder.header("Authorization", "Bearer $token")
            builder.build()
        } catch (e: IllegalArgumentException) {
            throw RegistryException("could not build the request to the registry at $host (check the URL and the token)")
        }
        try {
            return http.send(request, HttpResponse.BodyHandlers.ofString(StandardCharsets.UTF_8))
        } catch (e: HttpTimeoutException) {
            throw RegistryException("registry at $host timed out")
        } catch (e: IOException) {
            throw RegistryException("registry at $host is unreachable")
        } catch (e: InterruptedException) {
            Thread.currentThread().interrupt()
            throw RegistryException("interrupted while calling the registry at $host")
        }
    }

    private fun ensure(response: HttpResponse<String>, action: String) {
        val status = response.statusCode()
        if (status in 200..299) return
        when (status) {
            401, 403 -> throw RegistryException("registry rejected the credentials")
            404 -> throw RegistryException(
                "registry at $host answered 404 on $action; the base URL must be the Confluent-compatible root, e.g. /apis/ccompat/v7",
            )
            else -> throw RegistryException("registry at $host failed to $action: HTTP $status ${detail(response)}".trim())
        }
    }

    private fun isSubjectMissing(response: HttpResponse<String>): Boolean {
        val code = runCatching { json(response)["error_code"]?.asInt() }.getOrNull()
        return code != null && code != 404
    }

    private fun detail(response: HttpResponse<String>): String {
        val node = runCatching { json(response) }.getOrNull() ?: return ""
        val code = node["error_code"]?.takeIf { it.isIntegralNumber }?.asInt()
        val text = node["message"]?.asText().orEmpty()
        return listOfNotNull(code?.let { "error_code $it" }, text.ifEmpty { null }).joinToString(": ")
    }

    private fun message(response: HttpResponse<String>): String =
        runCatching { json(response)["message"]?.asText() }.getOrNull() ?: ""

    private fun json(response: HttpResponse<String>): JsonNode {
        val node = try {
            mapper.readTree(response.body())
        } catch (e: IOException) {
            null
        }
        if (node == null || node.isMissingNode || node.isNull) {
            throw RegistryException("registry at $host answered with a body that is not JSON")
        }
        return node
    }

    private fun intField(node: JsonNode, name: String): Int {
        val field = node[name]
        if (field == null || !field.isIntegralNumber || !field.canConvertToInt()) {
            throw RegistryException("registry at $host answered without a valid $name")
        }
        return field.asInt()
    }

    private fun enc(value: String): String = URLEncoder.encode(value, StandardCharsets.UTF_8).replace("+", "%20")
}
