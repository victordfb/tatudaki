package br.com.tatudaki.contracts.registry

import com.google.protobuf.Descriptors.Descriptor
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import java.nio.file.Files
import java.nio.file.Path
import org.junit.jupiter.api.Test

class TopicsTest {
    private val protoDir = Path.of("proto")

    private fun descriptorOf(message: String): Descriptor {
        val type = Class.forName("br.com.tatudaki.contracts.v1.$message")
        return type.getMethod("getDescriptor").invoke(null) as Descriptor
    }

    @Test
    fun `AC1_3 Topics table matches the topic list in the README table`() {
        val rows = Files.readAllLines(Path.of("README.md"))
            .mapNotNull { Regex("""^\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|""").find(it) }
            .map { it.groupValues[1] to it.groupValues[2] }
        rows shouldContainExactly Topics.all.map { it.topic to it.message }
    }

    @Test
    fun `AC1_3 Topics table matches the topic list in AGENTS_md`() {
        val line = Files.readAllLines(Path.of("..", "AGENTS.md")).single { it.contains("**Topics:**") }
        val topics = Regex("`([^`]+)`").findAll(line).map { it.groupValues[1] }.toList()
        topics shouldContainExactly Topics.all.map { it.topic }
    }

    @Test
    fun `subjects are the topic name plus -value and the 5 are distinct`() {
        Topics.all.map { it.subject } shouldContainExactly listOf(
            "tatudaki.purchase-requests-value",
            "tatudaki.quote-requests-value",
            "tatudaki.cava.buy-plans-value",
            "tatudaki.cava.quotes-value",
            "tatudaki.cava.purchases-recorded-value",
        )
        Topics.all.map { it.subject }.toSet().size shouldBe 5
    }

    @Test
    fun `AC1_3 every topic message has Envelope envelope = 1 in the descriptor and in its proto file`() {
        Topics.all.forEach { topic ->
            val field = descriptorOf(topic.message).findFieldByNumber(1)
            (topic.message to field.name) shouldBe (topic.message to "envelope")
            (topic.message to field.messageType.fullName) shouldBe
                (topic.message to "tatudaki.contracts.v1.Envelope")
            Files.readString(protoDir.resolve(topic.protoFile)) shouldContain "Envelope envelope = 1;"
        }
    }

    @Test
    fun `every topic proto file exists and defines its message`() {
        Topics.all.forEach {
            val text = Files.readString(protoDir.resolve(it.protoFile))
            text shouldContain Regex("""message\s+${it.message}\s*\{""").find(text)!!.value
        }
    }

    @Test
    fun `ProtoSources closure puts leaf files first and every import before its importer`() {
        val closure = ProtoSources(protoDir.toAbsolutePath()).closure(Topics.all.map { it.protoFile })
        val paths = closure.map { it.path }
        paths.toSet().size shouldBe paths.size
        paths.first() shouldBe "google/protobuf/timestamp.proto"
        paths.toSet() shouldBe (
            setOf(
                "google/protobuf/timestamp.proto",
                "tatudaki/contracts/v1/envelope.proto",
                "tatudaki/contracts/v1/product.proto",
                "tatudaki/contracts/v1/plan.proto",
            ) + Topics.all.map { it.protoFile }
            )
        closure.forEach { file ->
            file.imports.forEach { import -> (paths.indexOf(import) in 0 until paths.indexOf(file.path)) shouldBe true }
        }
        paths.size shouldBe 9
    }
}
