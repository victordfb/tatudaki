package br.com.tatudaki.contracts.registry

import java.security.MessageDigest

class RegistrarException(message: String) : RuntimeException(message)

data class RegisteredSubject(val subject: String, val id: Int, val version: Int)

class Registrar(
    private val client: RegistryClient,
    private val sources: ProtoSources,
    private val topics: List<TopicSubject> = Topics.all,
    private val level: String = COMPATIBILITY,
) {
    fun validate(): List<ProtoFile> = sources.closure(topics.map { it.protoFile })

    fun register(): List<RegisteredSubject> {
        val files = validate().filterNot { isWellKnown(it.path) }
        val topicPaths = topics.associateBy { it.protoFile }
        val deferred = mutableListOf<String>()

        files.map { subjectOf(it, topicPaths) }.forEach {
            if (!client.setCompatibility(it, level)) deferred += it
        }

        val existing = files.associate { it.path to client.latest(subjectOf(it, topicPaths)) }
        val failures = mutableListOf<String>()
        files.forEach { file ->
            val subject = subjectOf(file, topicPaths)
            val current = existing[file.path] ?: return@forEach
            if (current.schema == file.text && file.path !in topicPaths) return@forEach
            val refs = file.referenceImports().map { it to existing[it] }
            if (refs.any { it.second == null }) return@forEach
            val payload = SchemaPayload(file.text, refs.map { SchemaRef(it.first, it.first, it.second!!.version) })
            val verdict = client.checkCompatibility(subject, payload)
            if (verdict is Compatibility.Incompatible) {
                failures += "$subject: ${verdict.reasons.joinToString("; ")}"
            }
        }
        if (failures.isNotEmpty()) {
            throw RegistrarException(
                "registry refused the change, nothing was registered:\n" + failures.joinToString("\n") { "  - $it" },
            )
        }

        val done = mutableListOf<RegisteredSubject>()
        val versions = HashMap<String, Int>()
        try {
            files.forEach { file ->
                val refs = file.referenceImports().map { SchemaRef(it, it, versions.getValue(it)) }
                val stored = client.register(subjectOf(file, topicPaths), SchemaPayload(file.text, refs))
                versions[file.path] = stored.version
                done += RegisteredSubject(subjectOf(file, topicPaths), stored.id, stored.version)
            }
            deferred.forEach { client.setCompatibility(it, level) }
        } catch (e: RuntimeException) {
            val registered = done.joinToString { "${it.subject} v${it.version}" }.ifEmpty { "none" }
            throw RegistrarException("${e.message}; registered before the failure: $registered; re-run is idempotent")
        }
        return done
    }

    private fun ProtoFile.referenceImports(): List<String> = imports.filterNot(::isWellKnown)

    private fun subjectOf(file: ProtoFile, topicPaths: Map<String, TopicSubject>): String =
        topicPaths[file.path]?.subject ?: file.path

    fun dryRunListing(): List<String> {
        val files = validate().associateBy { it.path }
        return topics.map { "${it.subject}  sha256:${sha256(files.getValue(it.protoFile).text)}" }
    }

    companion object {
        const val COMPATIBILITY = "BACKWARD_TRANSITIVE"

        fun isWellKnown(path: String): Boolean = path.startsWith("google/protobuf/")

        fun sha256(text: String): String =
            MessageDigest.getInstance("SHA-256").digest(text.toByteArray(Charsets.UTF_8))
                .joinToString("") { "%02x".format(it) }
    }
}
