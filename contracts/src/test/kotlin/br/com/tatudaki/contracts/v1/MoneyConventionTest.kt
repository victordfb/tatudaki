package br.com.tatudaki.contracts.v1

import com.google.protobuf.Descriptors.Descriptor
import com.google.protobuf.Descriptors.FieldDescriptor
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.shouldBe
import io.kotest.matchers.string.shouldContain
import org.junit.jupiter.api.Test

/** R8: money is decimal text. The money field list is explicit; a new money field must join it. */
class MoneyConventionTest {

    private val moneyFields = listOf(
        "SourceOrder.shipping",
        "SourceOrder.cashback",
        "PlanItem.unit_price",
        "BuyPlan.pay_now",
        "BuyPlan.cashback",
        "BuyPlan.real_total",
        "BuyPlan.savings",
        "Quote.pay_now",
        "Quote.cashback",
        "Quote.real_total",
        "Quote.savings",
        "PurchasesRecorded.amount_paid",
    )

    private val moneyTokens = setOf(
        "price", "total", "amount", "fee", "cost", "paid", "pay", "cashback", "savings",
        "shipping", "freight", "discount", "money", "brl", "value",
    )

    private val notMoney = setOf("SourceOrder.shipping_basis")

    @Test
    fun `explicit money fields are strings`() {
        moneyFields.forEach { path ->
            val field = findField(path)
            (path to field.type) shouldBe (path to FieldDescriptor.Type.STRING)
            (path to field.isRepeated) shouldBe (path to false)
        }
    }

    @Test
    fun `explicit money fields document decimal text in the proto source`() {
        val comments = fieldComments()
        moneyFields.forEach { path ->
            val comment = comments[path]
            (path to (comment != null)) shouldBe (path to true)
            comment!!.lowercase() shouldContain "decimal"
        }
    }

    @Test
    fun `no other money-like field exists and no money-like field is a non-string`() {
        val explicit = moneyFields.toSet()
        val offenders = allMessages().flatMap { m ->
            m.fields.mapNotNull { f ->
                val path = "${m.name}.${f.name}"
                val moneyLike = ContractGuardTest.tokens(f.name).any { it in moneyTokens }
                when {
                    path in notMoney -> null
                    moneyLike && path !in explicit -> "$path is money-like but not in the money list"
                    moneyLike && f.type != FieldDescriptor.Type.STRING -> "$path is not a string"
                    else -> null
                }
            }
        }
        offenders.shouldBeEmpty()
    }

    @Test
    fun `no float or double field exists anywhere in the contract`() {
        val floating = setOf(
            FieldDescriptor.Type.FLOAT,
            FieldDescriptor.Type.DOUBLE,
        )
        val offenders = allMessages().flatMap { m ->
            m.fields.filter { it.type in floating }.map { "${m.name}.${it.name}" }
        }
        offenders.shouldBeEmpty()
    }

    @Test
    fun `savings is the only optional money field that may be negative and says so`() {
        val comments = fieldComments()
        comments.getValue("BuyPlan.savings").lowercase() shouldContain "negative"
        comments.getValue("Quote.savings").lowercase() shouldContain "negative"
        findField("BuyPlan.savings").hasPresence() shouldBe true
        findField("Quote.savings").hasPresence() shouldBe true
    }

    @Test
    fun `the convention header documents the money format in plan proto`() {
        val plan = protoSources().getValue("plan.proto")
        plan shouldContain "Money convention"
        plan shouldContain "\\d+\\.\\d{2}"
    }

    private fun allMessages(): List<Descriptor> {
        fun walk(d: Descriptor): List<Descriptor> = listOf(d) + d.nestedTypes.flatMap(::walk)
        return contractFiles.flatMap { f -> f.messageTypes.flatMap(::walk) }
    }

    private fun findField(path: String): FieldDescriptor {
        val (message, field) = path.split('.')
        return allMessages().first { it.name == message }.findFieldByName(field)
            ?: error("missing field $path")
    }

    /** Comments are not in descriptors, so they are read from the .proto text. */
    private fun fieldComments(): Map<String, String> {
        val messageStart = Regex("""^\s*message\s+(\w+)\s*\{""")
        val fieldLine = Regex("""^\s*(?:optional\s+|repeated\s+)?[\w.]+\s+(\w+)\s*=\s*\d+\s*;""")
        val result = mutableMapOf<String, String>()
        protoSources().values.forEach { text ->
            var current: String? = null
            val pending = mutableListOf<String>()
            text.lines().forEach { raw ->
                val line = raw.trim()
                when {
                    line.startsWith("//") -> pending += line.removePrefix("//").trim()
                    messageStart.containsMatchIn(line) -> {
                        current = messageStart.find(line)!!.groupValues[1]
                        pending.clear()
                    }
                    fieldLine.containsMatchIn(line) && current != null -> {
                        val name = fieldLine.find(line)!!.groupValues[1]
                        val trailing = line.substringAfter("//", "")
                        result["$current.$name"] = (pending + trailing).joinToString(" ")
                        pending.clear()
                    }
                    line.startsWith("}") -> {
                        current = null
                        pending.clear()
                    }
                    line.isEmpty() -> pending.clear()
                    else -> pending.clear()
                }
            }
        }
        return result
    }
}
