package br.com.tatudaki.contracts.registry

import java.net.URI
import java.nio.file.Path
import kotlin.system.exitProcess

data class Settings(
    val registryUrl: String?,
    val token: String?,
    val dryRun: Boolean,
    val requireRegistry: Boolean,
    val protoDir: Path,
)

class ConfigException(message: String) : RuntimeException(message)

object Main {
    private val LOOPBACK = setOf("localhost", "127.0.0.1", "[::1]")

    @JvmStatic
    fun main(args: Array<String>) {
        exitProcess(run(args.toList(), System.getenv(), System.out, System.err))
    }

    fun run(
        args: List<String>,
        env: Map<String, String>,
        out: java.io.PrintStream,
        err: java.io.PrintStream,
        clientFactory: (String, String?) -> RegistryClient = ::HttpRegistryClient,
    ): Int {
        try {
            val settings = parse(args, env)
            val registrar = { client: RegistryClient -> Registrar(client, ProtoSources(settings.protoDir)) }
            if (settings.registryUrl == null || settings.dryRun) {
                if (settings.registryUrl == null && settings.requireRegistry) {
                    throw ConfigException("no registry configured and requireRegistry is set")
                }
                out.println(if (settings.registryUrl == null) "no registry configured: dry run" else "dry run requested")
                registrar(NoRegistry).dryRunListing().forEach { out.println(it) }
                return 0
            }
            checkUrl(settings.registryUrl)
            val client = clientFactory(settings.registryUrl, settings.token)
            val done = registrar(client).register()
            done.forEach { out.println("${it.subject} id=${it.id} version=${it.version}") }
            return 0
        } catch (e: ConfigException) {
            err.println("registerSchemas: ${e.message}")
        } catch (e: ProtoException) {
            err.println("registerSchemas: ${e.message}")
        } catch (e: RegistrarException) {
            err.println("registerSchemas: ${e.message}")
        } catch (e: RegistryException) {
            err.println("registerSchemas: ${e.message}")
        }
        return 1
    }

    fun parse(args: List<String>, env: Map<String, String>): Settings {
        val named = args.filter { it.startsWith("--") }.associate {
            val key = it.removePrefix("--").substringBefore('=')
            key to it.substringAfter('=', "true")
        }
        val url = named["registry-url"]?.takeIf { it.isNotBlank() }
            ?: env["TATUDAKI_SCHEMA_REGISTRY_URL"]?.takeIf { it.isNotBlank() }
        val protoDir = named["proto-dir"] ?: throw ConfigException("missing --proto-dir")
        return Settings(
            registryUrl = url,
            token = parseToken(env["TATUDAKI_SCHEMA_REGISTRY_TOKEN"]),
            dryRun = named["dry-run"].toBoolean(),
            requireRegistry = named["require-registry"].toBoolean(),
            protoDir = Path.of(protoDir),
        )
    }

    private fun parseToken(raw: String?): String? {
        val token = raw?.trim()?.takeIf { it.isNotEmpty() } ?: return null
        if (token.any { it.isISOControl() || it.isWhitespace() }) {
            throw ConfigException("TATUDAKI_SCHEMA_REGISTRY_TOKEN contains control or whitespace characters")
        }
        return token
    }

    fun checkUrl(url: String) {
        val uri = runCatching { URI.create(url) }.getOrNull()
        val host = uri?.host
        val scheme = uri?.scheme
        val allowed = scheme == "https" || (scheme == "http" && host in LOOPBACK)
        if (!allowed || host == null) {
            throw ConfigException("the registry URL must be https (plain http only for localhost or 127.0.0.1)")
        }
    }

    private object NoRegistry : RegistryClient {
        override fun subjects(): List<String> = error("no registry")

        override fun latest(subject: String): RegisteredSchema? = error("no registry")

        override fun setCompatibility(subject: String, level: String): Boolean = error("no registry")

        override fun checkCompatibility(subject: String, payload: SchemaPayload): Compatibility =
            error("no registry")

        override fun register(subject: String, payload: SchemaPayload): RegisteredSchema = error("no registry")
    }
}
