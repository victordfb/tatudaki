package br.com.tatudaki.contracts.registry

import br.com.tatudaki.contracts.testonly.Unregistered
import br.com.tatudaki.contracts.v1.BuyPlan
import br.com.tatudaki.contracts.v1.Fixtures
import br.com.tatudaki.contracts.v1.PurchaseRequest
import com.google.protobuf.Message
import io.apicurio.registry.serde.Default4ByteIdHandler
import io.apicurio.registry.serde.protobuf.ProtobufKafkaDeserializer
import io.apicurio.registry.serde.protobuf.ProtobufKafkaSerializer
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Assumptions.assumeTrue
import org.junit.jupiter.api.BeforeEach
import org.junit.jupiter.api.Test
import java.io.File
import java.net.URI
import java.net.http.HttpClient
import java.net.http.HttpRequest
import java.net.http.HttpResponse
import java.nio.ByteBuffer

class LiveRoundTripTest {
    private val ccompatUrl: String = System.getenv("TATUDAKI_SCHEMA_REGISTRY_URL").orEmpty().trimEnd('/')
    private val nativeUrl: String = System.getenv("TATUDAKI_APICURIO_V3_URL")?.takeIf { it.isNotBlank() }
        ?: ccompatUrl.removeSuffix("/apis/ccompat/v7") + "/apis/registry/v3"
    private val outDir = File(System.getProperty("roundtrip.dir", "build/roundtrip"))
    private val phase: String? = System.getProperty("roundtrip.phase")

    @BeforeEach
    fun requireRegistry() {
        if (ccompatUrl.isEmpty()) {
            check(System.getenv("REQUIRE_REGISTRY") != "true") {
                "REQUIRE_REGISTRY=true but TATUDAKI_SCHEMA_REGISTRY_URL is not set"
            }
            assumeTrue(false, "TATUDAKI_SCHEMA_REGISTRY_URL is not set: live round trip skipped")
        }
        outDir.mkdirs()
    }

    @Test
    fun `Kotlin writes a PurchaseRequest that Python reads`() {
        assumeTrue(phase == null || phase == "write")
        val framed = serializer().serialize("tatudaki.purchase-requests", Fixtures.purchaseRequest)
        framed[0] shouldBe 0.toByte()
        (ByteBuffer.wrap(framed, 1, 4).int > 0) shouldBe true
        File(outDir, "purchase-request.framed").writeBytes(framed)
        val back = deserializer(PurchaseRequest::class.java).deserialize("tatudaki.purchase-requests", framed)
        back shouldBe Fixtures.purchaseRequest
    }

    @Test
    fun `Kotlin reads the BuyPlan written by Python`() {
        assumeTrue(phase == null || phase == "read")
        val framed = File(outDir, "buy-plan.framed").readBytes()
        val parsed = deserializer(BuyPlan::class.java).deserialize("tatudaki.cava.buy-plans", framed)
        parsed shouldBe Fixtures.buyPlan
    }

    @Test
    fun `an unregistered message is refused and the registry is unchanged`() {
        assumeTrue(phase == null || phase == "write")
        val before = subjects()
        shouldThrow<RuntimeException> {
            serializer().serialize("tatudaki.test.unregistered", Unregistered.newBuilder().setValue("x").build())
        }
        subjects() shouldBe before
    }

    @Test
    fun `an unknown schema id is rejected on read`() {
        assumeTrue(phase == null || phase == "write")
        val framed = ByteBuffer.allocate(6).put(0).putInt(2_000_000_000).put(0).array()
        shouldThrow<RuntimeException> {
            deserializer(PurchaseRequest::class.java).deserialize("tatudaki.purchase-requests", framed)
        }
    }

    private fun commonConfig(): MutableMap<String, Any> = mutableMapOf(
        "apicurio.registry.url" to nativeUrl,
        "apicurio.registry.id-handler" to Default4ByteIdHandler::class.java.name,
        "apicurio.registry.use-id" to "contentId",
        "apicurio.registry.serde.validation-enabled" to false,
    )

    private fun serializer(): ProtobufKafkaSerializer<Message> {
        val config = commonConfig()
        config["apicurio.registry.auto-register"] = false
        config["apicurio.registry.find-latest"] = true
        config["apicurio.registry.serde.send-type-ref"] = false
        config["apicurio.registry.serde.send-indexes"] = true
        return ProtobufKafkaSerializer<Message>().also { it.configure(config, false) }
    }

    private fun <T : Message> deserializer(type: Class<T>): ProtobufKafkaDeserializer<T> {
        val config = commonConfig()
        config["apicurio.registry.serde.read-type-ref"] = false
        config["apicurio.registry.serde.read-indexes"] = true
        config["apicurio.registry.deserializer.value.return-class"] = type
        return ProtobufKafkaDeserializer<T>().also { it.configure(config, false) }
    }

    private fun subjects(): String {
        val request = HttpRequest.newBuilder(URI.create("$ccompatUrl/subjects")).GET().build()
        val response = HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString())
        check(response.statusCode() == 200) { "GET /subjects answered ${response.statusCode()}" }
        return response.body()
    }
}
