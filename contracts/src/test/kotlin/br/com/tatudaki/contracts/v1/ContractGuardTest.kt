package br.com.tatudaki.contracts.v1

import com.google.protobuf.DescriptorProtos.DescriptorProto
import com.google.protobuf.DescriptorProtos.EnumDescriptorProto
import com.google.protobuf.DescriptorProtos.EnumValueDescriptorProto
import com.google.protobuf.DescriptorProtos.FieldDescriptorProto
import com.google.protobuf.DescriptorProtos.FileDescriptorProto
import com.google.protobuf.DescriptorProtos.MethodDescriptorProto
import com.google.protobuf.DescriptorProtos.ServiceDescriptorProto
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldNotBeEmpty
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

/** R11 guard: no customer location or personal data in any contract name. */
class ContractGuardTest {

    @Test
    fun `the v1 contract has no forbidden name token`() {
        val violations = contractFiles.flatMap { violations(it.toProto()) }
        violations.shouldBeEmpty()
    }

    @Test
    fun `the allow-list is empty`() {
        ALLOW_LIST.shouldBeEmpty()
    }

    @Test
    fun `the guard covers every contract file`() {
        contractFiles.map { it.name.substringAfterLast('/') }.toSet() shouldBe EXPECTED_PROTO_FILES
        contractFiles.all { it.`package` == CONTRACT_PACKAGE } shouldBe true
    }

    @Test
    fun `self-test a field named destination_cep is rejected`() {
        val violations = violations(fileWithField("destination_cep"))
        violations.shouldNotBeEmpty()
        violations.any { it.contains("destination_cep") } shouldBe true
    }

    @Test
    fun `self-test camel case names are split`() {
        violations(fileWithField("customerAddress")).size shouldBe 2
        violations(fileWithField("zipCode")).size shouldBe 1
    }

    @Test
    fun `self-test each forbidden token is rejected as a field name`() {
        FORBIDDEN.forEach { token ->
            violations(fileWithField("x_${token}_y")).shouldNotBeEmpty()
        }
    }

    @Test
    fun `self-test forbidden names in messages, enum values and rpc methods are rejected`() {
        val file = FileDescriptorProto.newBuilder()
            .setName("bad.proto")
            .addMessageType(DescriptorProto.newBuilder().setName("CustomerRecord"))
            .addEnumType(
                EnumDescriptorProto.newBuilder().setName("Kind").addValue(
                    EnumValueDescriptorProto.newBuilder().setName("KIND_POSTAL").setNumber(0),
                ),
            )
            .addService(
                ServiceDescriptorProto.newBuilder().setName("Svc").addMethod(
                    MethodDescriptorProto.newBuilder().setName("GetAddress")
                        .setInputType(".x.In").setOutputType(".x.Out"),
                ),
            )
            .build()
        violations(file).size shouldBe 3
    }

    @Test
    fun `self-test a clean file has no violation and brand and model are not matches`() {
        violations(fileWithField("brand")).shouldBeEmpty()
        violations(fileWithField("model")).shouldBeEmpty()
        violations(fileWithField("late_items")).shouldBeEmpty()
    }

    @Test
    fun `self-test the guard reaches nested messages`() {
        val nested = DescriptorProto.newBuilder().setName("Outer")
            .addNestedType(
                DescriptorProto.newBuilder().setName("Inner").addField(
                    FieldDescriptorProto.newBuilder().setName("email").setNumber(1)
                        .setType(FieldDescriptorProto.Type.TYPE_STRING),
                ),
            )
        val file = FileDescriptorProto.newBuilder().setName("n.proto").addMessageType(nested).build()
        violations(file).size shouldBe 1
    }

    private fun fileWithField(fieldName: String): FileDescriptorProto =
        FileDescriptorProto.newBuilder()
            .setName("synthetic.proto")
            .setPackage(CONTRACT_PACKAGE)
            .addMessageType(
                DescriptorProto.newBuilder().setName("Synthetic").addField(
                    FieldDescriptorProto.newBuilder().setName(fieldName).setNumber(1)
                        .setType(FieldDescriptorProto.Type.TYPE_STRING),
                ),
            )
            .build()

    companion object {
        /** Empty on purpose (D5): an entry needs a written justification next to it. */
        val ALLOW_LIST: Set<String> = emptySet()

        val FORBIDDEN: Set<String> = setOf(
            "cep", "zip", "postal", "address", "endereco", "street", "city", "state",
            "center", "centre", "assembly", "workshop", "destination", "name", "email",
            "phone", "cpf", "cnpj", "document", "customer", "buyer", "recipient",
            "lat", "lng", "latitude", "longitude",
        )

        private val CAMEL = Regex("(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

        fun tokens(name: String): List<String> =
            name.replace(CAMEL, "_").split('_').filter { it.isNotEmpty() }.map { it.lowercase() }

        private fun check(kind: String, path: String, name: String): List<String> {
            if (path in ALLOW_LIST) return emptyList()
            val hits = tokens(name).filter { it in FORBIDDEN }
            return hits.map { "$kind $path: token '$it'" }
        }

        fun violations(file: FileDescriptorProto): List<String> {
            val out = mutableListOf<String>()
            fun enumType(prefix: String, e: EnumDescriptorProto) {
                out += check("enum", "$prefix${e.name}", e.name)
                e.valueList.forEach { out += check("enum value", "$prefix${e.name}.${it.name}", it.name) }
            }
            fun message(prefix: String, m: DescriptorProto) {
                val path = "$prefix${m.name}"
                out += check("message", path, m.name)
                m.fieldList.forEach { out += check("field", "$path.${it.name}", it.name) }
                m.enumTypeList.forEach { enumType("$path.", it) }
                m.nestedTypeList.forEach { message("$path.", it) }
            }
            file.messageTypeList.forEach { message("", it) }
            file.enumTypeList.forEach { enumType("", it) }
            file.serviceList.forEach { s ->
                out += check("service", s.name, s.name)
                s.methodList.forEach { out += check("rpc", "${s.name}.${it.name}", it.name) }
            }
            return out
        }
    }
}
