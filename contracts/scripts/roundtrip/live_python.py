"""Live round trip, Python side, through the registry's Confluent-compatible API.

Usage: live_python.py write|read <output-dir>
Needs `confluent-kafka[protobuf]` and TATUDAKI_SCHEMA_REGISTRY_URL; stubs from TATUDAKI_STUBS_DIR.
"""

import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

try:
    from confluent_kafka.schema_registry import SchemaRegistryClient
    from confluent_kafka.schema_registry.protobuf import ProtobufDeserializer, ProtobufSerializer
    from confluent_kafka.serialization import MessageField, SerializationContext
except ImportError:
    sys.exit("confluent-kafka[protobuf] is not installed in this environment (the CI job installs it)")

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory  # noqa: E402

PURCHASE_TOPIC = "tatudaki.purchase-requests"
PLAN_TOPIC = "tatudaki.cava.buy-plans"
UNREGISTERED_TOPIC = "tatudaki.test.unregistered"


def registry_client() -> SchemaRegistryClient:
    url = os.environ.get("TATUDAKI_SCHEMA_REGISTRY_URL", "").strip()
    if not url:
        sys.exit("TATUDAKI_SCHEMA_REGISTRY_URL is not set")
    conf = {"url": url}
    token = os.environ.get("TATUDAKI_SCHEMA_REGISTRY_TOKEN", "").strip()
    if token:
        conf.update({"bearer.auth.credentials.source": "STATIC_TOKEN", "bearer.auth.token": token})
    return SchemaRegistryClient(conf)


def context(topic: str) -> SerializationContext:
    return SerializationContext(topic, MessageField.VALUE)


def serializer(client: SchemaRegistryClient, message_type):
    conf = {"auto.register.schemas": False, "use.latest.version": True}
    return ProtobufSerializer(message_type, client, conf)


def unregistered_type():
    proto = descriptor_pb2.FileDescriptorProto(name="tatudaki/test/v1/unregistered.proto", package="tatudaki.test.v1", syntax="proto3")
    message = proto.message_type.add(name="Unregistered")
    message.field.add(name="value", number=1, type=descriptor_pb2.FieldDescriptorProto.TYPE_STRING, label=descriptor_pb2.FieldDescriptorProto.LABEL_OPTIONAL)
    pool = descriptor_pool.DescriptorPool()
    pool.Add(proto)
    return message_factory.GetMessageClass(pool.FindMessageTypeByName("tatudaki.test.v1.Unregistered"))


def subjects(client: SchemaRegistryClient) -> list:
    return sorted(client.get_subjects())


def expect_failure(action, what: str) -> None:
    try:
        action()
    except Exception as error:  # noqa: BLE001
        print(f"ok: {what} was refused ({type(error).__name__})")
        return
    sys.exit(f"{what} was accepted but must be refused")


def write(out_dir: Path) -> None:
    client = registry_client()
    framed = serializer(client, type(fixtures.buy_plan()))(fixtures.buy_plan(), context(PLAN_TOPIC))
    (out_dir / "buy-plan.framed").write_bytes(framed)

    before = subjects(client)
    unregistered = unregistered_type()
    expect_failure(lambda: serializer(client, unregistered)(unregistered(value="x"), context(UNREGISTERED_TOPIC)), "serializing an unregistered schema")
    if subjects(client) != before:
        sys.exit("the subject list changed: a client registered a schema")

    unknown = b"\x00" + struct.pack(">I", 2_000_000_000) + b"\x00"
    purchase_type = type(fixtures.purchase_request())
    expect_failure(lambda: ProtobufDeserializer(purchase_type, {"use.deprecated.format": False}, client)(unknown, context(PURCHASE_TOPIC)), "reading an unknown schema id")


def read(out_dir: Path) -> None:
    client = registry_client()
    expected = fixtures.purchase_request()
    framed = (out_dir / "purchase-request.framed").read_bytes()
    parsed = ProtobufDeserializer(type(expected), {"use.deprecated.format": False}, client)(framed, context(PURCHASE_TOPIC))
    if parsed != expected:
        sys.exit("the PurchaseRequest written by the JVM differs from the fixture")
    print("ok: PurchaseRequest written by the JVM equals the fixture")


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] not in {"write", "read"}:
        sys.exit(__doc__)
    out_dir = Path(sys.argv[2])
    out_dir.mkdir(parents=True, exist_ok=True)
    {"write": write, "read": read}[sys.argv[1]](out_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
