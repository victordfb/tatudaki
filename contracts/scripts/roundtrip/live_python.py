"""Live round trip, Python side, through the registry's Confluent-compatible API.

Usage: live_python.py write|read <output-dir>
Needs only `protobuf` (stubs from TATUDAKI_STUBS_DIR) and TATUDAKI_SCHEMA_REGISTRY_URL.

The Confluent wire format is written and read by hand, because confluent-kafka's protobuf serde
expects each registered schema to be a base64 FileDescriptorProto, while the registry here holds
the .proto text (Q61 D14). A frame is: magic byte 0, 4-byte big-endian schema id, the message
indexes (zigzag varint count, then zigzag varint indexes; the common path [0] is a single 0 byte),
and the protobuf payload.
"""

import json
import os
import struct
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fixtures  # noqa: E402

PURCHASE_TOPIC = "tatudaki.purchase-requests"
PLAN_TOPIC = "tatudaki.cava.buy-plans"
UNREGISTERED_TOPIC = "tatudaki.test.unregistered"
MAGIC_BYTE = 0


def _zigzag_encode(value: int) -> bytes:
    unsigned = (value << 1) ^ (value >> 63)
    out = bytearray()
    while True:
        low = unsigned & 0x7F
        unsigned >>= 7
        if unsigned:
            out.append(low | 0x80)
        else:
            out.append(low)
            return bytes(out)


def _zigzag_decode(data: bytes, position: int) -> tuple:
    unsigned = 0
    shift = 0
    while True:
        if position >= len(data):
            raise ValueError("truncated varint in the message indexes")
        byte = data[position]
        position += 1
        unsigned |= (byte & 0x7F) << shift
        if not byte & 0x80:
            break
        shift += 7
        if shift > 63:
            raise ValueError("varint too long in the message indexes")
    return (unsigned >> 1) ^ -(unsigned & 1), position


def message_path(descriptor) -> list:
    path = []
    while descriptor.containing_type is not None:
        path.append(list(descriptor.containing_type.nested_types_by_name).index(descriptor.name))
        descriptor = descriptor.containing_type
    path.append(list(descriptor.file.message_types_by_name).index(descriptor.name))
    return list(reversed(path))


def encode_indexes(path: list) -> bytes:
    if path == [0]:
        return b"\x00"
    return _zigzag_encode(len(path)) + b"".join(_zigzag_encode(index) for index in path)


def encode_frame(schema_id: int, message) -> bytes:
    header = struct.pack(">bI", MAGIC_BYTE, schema_id)
    return header + encode_indexes(message_path(message.DESCRIPTOR)) + message.SerializeToString()


def decode_frame(data: bytes) -> tuple:
    """Returns (schema id, message indexes, payload)."""
    if len(data) < 6 or data[0] != MAGIC_BYTE:
        raise ValueError("not a Confluent frame: bad magic byte or too short")
    (schema_id,) = struct.unpack(">I", data[1:5])
    count, position = _zigzag_decode(data, 5)
    if count == 0:
        return schema_id, [0], data[position:]
    if count < 0:
        raise ValueError("negative message index count")
    indexes = []
    for _ in range(count):
        index, position = _zigzag_decode(data, position)
        indexes.append(index)
    return schema_id, indexes, data[position:]


class Registry:
    def __init__(self) -> None:
        url = os.environ.get("TATUDAKI_SCHEMA_REGISTRY_URL", "").strip()
        if not url:
            sys.exit("TATUDAKI_SCHEMA_REGISTRY_URL is not set")
        self.url = url.rstrip("/")
        self.token = os.environ.get("TATUDAKI_SCHEMA_REGISTRY_TOKEN", "").strip()

    def get(self, path: str):
        request = urllib.request.Request(self.url + path)
        request.add_header("Accept", "application/vnd.schemaregistry.v1+json, application/json")
        if self.token:
            request.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            return json.load(response)

    def subjects(self) -> list:
        return sorted(self.get("/subjects"))

    def subject_id(self, subject: str) -> int:
        return int(self.get(f"/subjects/{urllib.parse.quote(subject, safe='')}/versions/latest")["id"])

    def schema_exists(self, schema_id: int) -> bool:
        try:
            self.get(f"/schemas/ids/{schema_id}")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
            raise
        return True


def expect_failure(action, what: str) -> None:
    try:
        action()
    except Exception as error:  # noqa: BLE001
        print(f"ok: {what} was refused ({type(error).__name__})")
        return
    sys.exit(f"{what} was accepted but must be refused")


def read_message(registry: Registry, topic: str, message_type, framed: bytes):
    schema_id, indexes, payload = decode_frame(framed)
    if not registry.schema_exists(schema_id):
        raise LookupError(f"schema id {schema_id} is not in the registry")
    if schema_id != registry.subject_id(f"{topic}-value"):
        raise LookupError(f"schema id {schema_id} is not the one of {topic}-value")
    if indexes != message_path(message_type.DESCRIPTOR):
        raise ValueError(f"message indexes {indexes} do not name {message_type.DESCRIPTOR.full_name}")
    message = message_type()
    message.ParseFromString(payload)
    return message


def write(out_dir: Path) -> None:
    registry = Registry()
    plan = fixtures.buy_plan()
    framed = encode_frame(registry.subject_id(f"{PLAN_TOPIC}-value"), plan)
    (out_dir / "buy-plan.framed").write_bytes(framed)

    before = registry.subjects()
    expect_failure(lambda: registry.subject_id(f"{UNREGISTERED_TOPIC}-value"), "serializing an unregistered schema")
    if registry.subjects() != before:
        sys.exit("the subject list changed: a client registered a schema")

    unknown = struct.pack(">bI", MAGIC_BYTE, 2_000_000_000) + b"\x00"
    purchase_type = type(fixtures.purchase_request())
    expect_failure(lambda: read_message(registry, PURCHASE_TOPIC, purchase_type, unknown), "reading an unknown schema id")


def read(out_dir: Path) -> None:
    registry = Registry()
    expected = fixtures.purchase_request()
    framed = (out_dir / "purchase-request.framed").read_bytes()
    parsed = read_message(registry, PURCHASE_TOPIC, type(expected), framed)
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
