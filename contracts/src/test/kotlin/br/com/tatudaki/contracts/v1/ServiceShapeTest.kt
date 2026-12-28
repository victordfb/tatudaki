package br.com.tatudaki.contracts.v1

import com.google.protobuf.Descriptors.FieldDescriptor
import io.kotest.matchers.collections.shouldContainExactlyInAnyOrder
import io.kotest.matchers.shouldBe
import org.junit.jupiter.api.Test

class ServiceShapeTest {

    private val service get() = IntegrationEvent.getDescriptor().file.findServiceByName("RelayGateway")

    @Test
    fun `RelayGateway has exactly the three RPCs`() {
        service.methods.map { it.name }
            .shouldContainExactlyInAnyOrder("QueryPendingEvents", "ConfirmEvents", "IngestCavaMessages")
    }

    @Test
    fun `each RPC has its own request and response type and is unary`() {
        val expected = mapOf(
            "QueryPendingEvents" to ("QueryPendingEventsRequest" to "QueryPendingEventsResponse"),
            "ConfirmEvents" to ("ConfirmEventsRequest" to "ConfirmEventsResponse"),
            "IngestCavaMessages" to ("IngestCavaMessagesRequest" to "IngestCavaMessagesResponse"),
        )
        service.methods.forEach { m ->
            (m.inputType.name to m.outputType.name) shouldBe expected.getValue(m.name)
            m.isClientStreaming shouldBe false
            m.isServerStreaming shouldBe false
        }
    }

    @Test
    fun `payload fields are bytes`() {
        IntegrationEvent.getDescriptor().findFieldByName("payload").type shouldBe FieldDescriptor.Type.BYTES
        CavaMessage.getDescriptor().findFieldByName("payload").type shouldBe FieldDescriptor.Type.BYTES
    }

    @Test
    fun `gateway message fields match the plan`() {
        IntegrationEvent.getDescriptor().fields.map { it.name }
            .shouldContainExactlyInAnyOrder("event_id", "topic", "key", "payload", "type")
        CavaMessage.getDescriptor().fields.map { it.name }
            .shouldContainExactlyInAnyOrder("topic", "key", "payload", "message_id")
        ConfirmEventsRequest.getDescriptor().fields.map { it.name } shouldBe listOf("event_ids")
        ConfirmEventsResponse.getDescriptor().fields.map { it.name } shouldBe listOf("confirmed_count")
        IngestCavaMessagesResponse.getDescriptor().fields.map { it.name } shouldBe listOf("accepted_message_ids")
        QueryPendingEventsRequest.getDescriptor().fields.map { it.name } shouldBe listOf("limit")
    }

    @Test
    fun `java and grpc-kotlin stubs are generated`() {
        RelayGatewayGrpc.getServiceDescriptor().name shouldBe "tatudaki.contracts.v1.RelayGateway"
        RelayGatewayGrpc.RelayGatewayImplBase::class.java.simpleName shouldBe "RelayGatewayImplBase"
        RelayGatewayGrpc.RelayGatewayBlockingStub::class.java.simpleName shouldBe
            "RelayGatewayBlockingStub"
        RelayGatewayGrpcKt.RelayGatewayCoroutineImplBase::class.java.simpleName shouldBe
            "RelayGatewayCoroutineImplBase"
        RelayGatewayGrpcKt.RelayGatewayCoroutineStub::class.java.simpleName shouldBe
            "RelayGatewayCoroutineStub"
    }

    @Test
    fun `all nine proto files are present`() {
        protoSources().keys shouldContainExactlyInAnyOrder EXPECTED_PROTO_FILES
    }

    @Test
    fun `every proto file is compiled into the descriptor set`() {
        val compiled = contractFiles.flatMap { f ->
            f.dependencies + f
        }.filter { it.`package` == CONTRACT_PACKAGE }.map { it.name.substringAfterLast('/') }.toSet()
        compiled shouldBe EXPECTED_PROTO_FILES
    }

    @Test
    fun `all files declare the package and the java options`() {
        protoSources().forEach { (_, text) ->
            (text.contains("package tatudaki.contracts.v1;")) shouldBe true
            (text.contains("option java_multiple_files = true;")) shouldBe true
            (text.contains("option java_package = \"br.com.tatudaki.contracts.v1\";")) shouldBe true
        }
    }
}
