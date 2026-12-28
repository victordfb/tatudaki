package br.com.tatudaki.contracts.registry

import java.nio.charset.StandardCharsets
import java.nio.file.Files
import java.nio.file.Path

class ProtoException(message: String) : RuntimeException(message)

data class ProtoFile(val path: String, val text: String, val imports: List<String>)

class ProtoSources(
    private val protoRoot: Path,
    private val fallback: (String) -> String? = ::readFromClasspath,
) {
    private val cache = LinkedHashMap<String, ProtoFile>()

    fun load(path: String): ProtoFile = cache.getOrPut(path) {
        val text = read(path)
        ProtoFile(path, text, IMPORT.findAll(text).map { it.groupValues[1] }.toList())
    }

    fun closure(entries: List<String>): List<ProtoFile> {
        val ordered = LinkedHashMap<String, ProtoFile>()
        val visiting = LinkedHashSet<String>()

        fun visit(path: String) {
            if (path in ordered) return
            if (!visiting.add(path)) throw ProtoException("import cycle through $path")
            val file = load(path)
            file.imports.forEach(::visit)
            visiting.remove(path)
            ordered[path] = file
        }
        entries.forEach(::visit)
        return ordered.values.toList()
    }

    private fun read(path: String): String {
        val local = protoRoot.resolve(path).normalize()
        if (local.startsWith(protoRoot.normalize()) && Files.isRegularFile(local)) {
            return Files.readString(local, StandardCharsets.UTF_8)
        }
        return fallback(path)
            ?: throw ProtoException("proto file not found: $path (looked in $protoRoot and the protobuf jar)")
    }

    private companion object {
        val IMPORT = Regex("""^\s*import\s+(?:public\s+|weak\s+)?"([^"]+)"\s*;""", RegexOption.MULTILINE)

        fun readFromClasspath(path: String): String? =
            ProtoSources::class.java.classLoader.getResourceAsStream(path)
                ?.use { String(it.readAllBytes(), StandardCharsets.UTF_8) }
    }
}
