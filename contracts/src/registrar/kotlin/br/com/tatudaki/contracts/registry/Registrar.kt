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

        val done = mutableListOf<RegisteredSubject>()
        val changed = mutableListOf<RegisteredSubject>()
        val versions = HashMap<String, Int>()
        try {
            files.forEach { file ->
                val subject = subjectOf(file, topicPaths)
                val refImports = file.referenceImports()
                val current = client.latest(subject)
                val refs = refImports.map { SchemaRef(it, it, versions.getValue(it)) }
                if (current != null && current.schema == file.text && current.references.toSet() == refs.toSet()) {
                    versions[file.path] = current.version
                    done += RegisteredSubject(subject, current.id, current.version)
                    return@forEach
                }
                val stored = client.register(subject, SchemaPayload(file.text, refs))
                versions[file.path] = stored.version
                val registered = RegisteredSubject(subject, stored.id, stored.version)
                done += registered
                changed += registered
            }
            deferred.forEach { client.setCompatibility(it, level) }
        } catch (e: RuntimeException) {
            val registered = changed.joinToString { "${it.subject} v${it.version}" }.ifEmpty { "none" }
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
