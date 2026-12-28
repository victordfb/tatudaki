package br.com.tatudaki.contracts.registry

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import java.nio.file.Files
import java.nio.file.Path
import org.junit.jupiter.api.Test

class ProtoSourcesTest {
    private fun dir(vararg files: Pair<String, String>): Path {
        val root = Files.createTempDirectory("tatudaki-ps")
        files.forEach { (name, text) ->
            val target = root.resolve(name)
            Files.createDirectories(target.parent)
            Files.writeString(target, text)
        }
        return root
    }

    private fun proto(vararg imports: String) =
        "syntax = \"proto3\";\n" + imports.joinToString("") { "import \"$it\";\n" } + "message M {}\n"

    @Test
    fun `a missing import fails with the missing path`() {
        val root = dir("a/a.proto" to proto("a/missing.proto"))
        val failure = shouldThrow<ProtoException> { ProtoSources(root, fallback = { null }).closure(listOf("a/a.proto")) }
        failure.message!! shouldContain "a/missing.proto"
    }

    @Test
    fun `a missing entry file fails`() {
        val root = dir()
        shouldThrow<ProtoException> { ProtoSources(root, fallback = { null }).closure(listOf("nope.proto")) }
    }

    @Test
    fun `an import cycle fails instead of looping`() {
        val root = dir("a.proto" to proto("b.proto"), "b.proto" to proto("a.proto"))
        shouldThrow<ProtoException> { ProtoSources(root, fallback = { null }).closure(listOf("a.proto")) }
            .message!! shouldContain "cycle"
    }

    @Test
    fun `a diamond import lists the shared leaf once and first`() {
        val root = dir(
            "top.proto" to proto("l.proto", "r.proto"),
            "l.proto" to proto("leaf.proto"),
            "r.proto" to proto("leaf.proto"),
            "leaf.proto" to proto(),
        )
        ProtoSources(root, fallback = { null }).closure(listOf("top.proto")).map { it.path }
            .shouldContainExactly("leaf.proto", "l.proto", "r.proto", "top.proto")
    }

    @Test
    fun `public and weak imports are followed`() {
        val root = dir(
            "a.proto" to "import public \"b.proto\";\nimport weak \"c.proto\";\n",
            "b.proto" to proto(),
            "c.proto" to proto(),
        )
        ProtoSources(root, fallback = { null }).closure(listOf("a.proto")).map { it.path }
            .shouldContainExactly("b.proto", "c.proto", "a.proto")
    }

    @Test
    fun `the fallback supplies files not found locally and the protobuf jar has timestamp`() {
        val root = dir("a.proto" to proto("google/protobuf/timestamp.proto"))
        val files = ProtoSources(root).closure(listOf("a.proto"))
        files.map { it.path } shouldContainExactly listOf("google/protobuf/timestamp.proto", "a.proto")
        files.first().text shouldContain "message Timestamp"
    }

    @Test
    fun `a path escaping the proto root is not read locally`() {
        val outer = dir("secret.proto" to proto())
        val inner = outer.resolve("root").also { Files.createDirectories(it) }
        shouldThrow<ProtoException> { ProtoSources(inner, fallback = { null }).load("../secret.proto") }
    }

    @Test
    fun `text is read as UTF-8 unchanged`() {
        val root = dir("u.proto" to "// ação – 日本\nmessage U {}\n")
        ProtoSources(root, fallback = { null }).load("u.proto").text shouldBe "// ação – 日本\nmessage U {}\n"
    }
}
