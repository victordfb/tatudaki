package br.com.tatudaki.contracts.v1

import com.google.protobuf.Descriptors.Descriptor
import io.kotest.assertions.withClue
import io.kotest.matchers.collections.shouldContainExactlyInAnyOrder
import io.kotest.matchers.shouldBe
import io.kotest.matchers.shouldNotBe
import java.io.File
import org.junit.jupiter.api.Test

class GoldenRoundTripTest {
    private val root = File("src/test/resources/roundtrip")
    private val regenerate = System.getProperty("regenerateGoldens") == "true"
    private val hint = "run the golden regeneration (see contracts/README.md) and review the diff"

    init {
        if (regenerate) {
            File(root, "jvm").mkdirs()
            Fixtures.byTopicMessage.forEach { (name, message) ->
                File(root, "jvm/$name.bin").writeBytes(message.toByteArray())
            }
        }
    }

    private fun golden(side: String, name: String) = File(root, "$side/$name.bin").readBytes()

    @Test
    fun `AC6_1 each side has exactly one golden per message`() {
        val expected = Fixtures.byTopicMessage.keys.map { "$it.bin" }
        listOf("jvm", "python").forEach { side ->
            File(root, side).list()!!.toList() shouldContainExactlyInAnyOrder expected
        }
    }

    @Test
    fun `AC6_1 goldens are plain Protobuf, not empty and without a Confluent header`() {
        Fixtures.byTopicMessage.keys.forEach { name ->
            listOf("jvm", "python").forEach { side ->
                val bytes = golden(side, name)
                withClue("$side/$name.bin") {
                    bytes.isNotEmpty() shouldBe true
                    bytes[0].toInt() shouldNotBe 0
                }
            }
        }
    }

    @Test
    fun `AC6_2 payloads serialized by Python parse to the JVM fixtures`() {
        Fixtures.byTopicMessage.forEach { (name, expected) ->
            val parsed = expected.parserForType.parseFrom(golden("python", name))
            withClue("python/$name.bin parsed by the JVM differs from the fixture; $hint") {
                parsed shouldBe expected
            }
        }
    }

    @Test
    fun `AC6_2 the JVM serialization of the fixtures equals the committed jvm goldens`() {
        Fixtures.byTopicMessage.forEach { (name, message) ->
            withClue("jvm/$name.bin drifted; $hint") {
                message.toByteArray().toList() shouldBe golden("jvm", name).toList()
            }
        }
    }

    @Test
    fun `AC6_2 JVM goldens parse back to the fixtures`() {
        Fixtures.byTopicMessage.forEach { (name, expected) ->
            expected.parserForType.parseFrom(golden("jvm", name)) shouldBe expected
        }
    }

    @Test
    fun `python and jvm goldens carry the same bytes`() {
        Fixtures.byTopicMessage.keys.forEach { name ->
            withClue(name) { golden("python", name).toList() shouldBe golden("jvm", name).toList() }
        }
    }

    @Test
    fun `AC6_5 money strings, optional presence and timestamp nanos survive from the Python payload`() {
        val plan = BuyPlan.parseFrom(golden("python", "buy_plan"))
        plan.hasSavings() shouldBe true
        plan.savings shouldBe "-2.00"
        plan.getSourceOrders(0).getItems(0).unitPrice shouldBe "10.50"
        plan.payNow shouldBe "20.90"
        plan.dataAsOf.seconds shouldBe 1_800_000_000L
        plan.dataAsOf.nanos shouldBe 5
        plan.hasReason() shouldBe false
        val quote = Quote.parseFrom(golden("python", "quote"))
        quote.savings shouldBe "0.00"
        quote.hasSavings() shouldBe true
        quote.dataAsOf.nanos shouldBe 5
        val recorded = PurchasesRecorded.parseFrom(golden("python", "purchases_recorded"))
        recorded.placedAt.nanos shouldBe 5
        recorded.amountPaid shouldBe "19.90"
        recorded.hasTracking() shouldBe true
    }

    @Test
    fun `AC6_5 an explicit empty savings is distinguishable from an unset one in the bytes`() {
        val unset = BuyPlan.newBuilder().build().toByteArray()
        val empty = BuyPlan.newBuilder().setSavings("").build().toByteArray()
        unset.size shouldBe 0
        (empty.size > 0) shouldBe true
        BuyPlan.parseFrom(empty).hasSavings() shouldBe true
        BuyPlan.parseFrom(unset).hasSavings() shouldBe false
    }

    @Test
    fun `no contract message has a map field so serialization is deterministic across languages`() {
        fun walk(d: Descriptor): List<Descriptor> = listOf(d) + d.nestedTypes.flatMap(::walk)
        val all = contractFiles.flatMap { it.messageTypes }.flatMap(::walk)
        (all.size > 10) shouldBe true
        all.forEach { d ->
            withClue(d.fullName) { d.fields.none { it.isMapField } shouldBe true }
        }
    }
}
