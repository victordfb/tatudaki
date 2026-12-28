# contracts

Protobuf contracts of package `tatudaki.contracts.v1`; created in #68 [M7-1]. `calendar/br-national-holidays-2026-2030.json` is the shared Brazilian national-holiday fixture (B2): Cava (#2) and the store (#58) test their calendars against it.

## Layout

- `proto/tatudaki/contracts/v1/`: `envelope.proto`, `product.proto` (`ProductIdentifier`, `Line`), `purchase_request.proto`, `quote_request.proto`, `plan.proto` (types shared by plans and quotes), `buy_plan.proto`, `quote.proto`, `purchases_recorded.proto`, `relay_gateway.proto` (gRPC `RelayGateway`).
- Every top-level message has `Envelope envelope = 1` (`message_id`, `occurred_at`, `producer`). `message_id` is the consumer's idempotency key: a repeated one has no effect.
- `buf.yaml` (lint `STANDARD`, breaking `FILE`; the only lint exception is an inline `buf:lint:ignore SERVICE_SUFFIX` in `relay_gateway.proto`, because the service is named `RelayGateway`), `buf.gen.yaml` (Python plugin pinned to `v37.1`, protoc 37.1, the line of Java protobuf 4.37.1; its Python runtime is `protobuf` 7.37.1, so stubs need `protobuf>=7.37.1,<8`), `scripts/generate-python.{sh,ps1}`.
- A standalone Gradle build (`settings.gradle.kts`, `build.gradle.kts`, `gradle/libs.versions.toml`) that generates Java, gRPC-Java and gRPC-Kotlin classes. The store and the relay use it with `includeBuild("../contracts")`. `registerSchemas` (#69) lives in this build (see below); it is not part of `build`.

## Topics and keys

| Topic | Message | Kafka key |
|---|---|---|
| `tatudaki.purchase-requests` | `PurchaseRequest` | `request_id` (batch id) |
| `tatudaki.quote-requests` | `QuoteRequest` | `quote_request_id` |
| `tatudaki.cava.buy-plans` | `BuyPlan` | `request_id` (batch id) |
| `tatudaki.cava.quotes` | `Quote` | `quote_request_id` |
| `tatudaki.cava.purchases-recorded` | `PurchasesRecorded` | `request_id` (batch id) |

Gateway `payload` fields hold plain Protobuf bytes of the topic's message; the relay adds the Confluent framing (#72, #73).

## Money

Every money field is a `string`: a decimal amount in BRL in the format `-?\d+\.\d{2}`, for example `"1234.56"`. Exactly 2 decimal places, `.` as separator, no thousands separator, no currency symbol, no exponent. Amounts are non-negative except `savings`. Rounding is the producer's (half-up). Dates are `YYYY-MM-DD` strings; instants are `google.protobuf.Timestamp`.

## Build and test

```
./gradlew build          # in contracts/: generates the stubs, compiles, runs the tests
sh scripts/generate-python.sh   # or scripts/generate-python.ps1 on Windows; needs buf; writes cava/build/generated/ (git-ignored)
buf lint
buf breaking --against '.git#branch=main,subdir=contracts'
```

The Python stubs need the `protobuf` runtime, which is not a dependency of Cava yet (a separate maintainer step). CI generates the stubs and imports them in a temporary virtual environment.

`FieldNumberStabilityTest` (run by `./gradlew build`) is the local stand-in for `buf breaking`, which is not run locally. Manual check of the breaking rule: on a scratch branch change the number of `BuyPlan.version` and expect `buf breaking` to fail.

## Evolution rules

Add fields only; never renumber a field, and never reuse a number or a name: when a field is removed, `reserve` its number and its name. Add enum values at the end, never change a value, and keep `_UNSPECIFIED = 0` (consumers reject it; unknown values from a newer producer are preserved and the consumer decides). Never change a field type. No customer location or personal data (CEP, address, assembly center, name, email, document, ...) may enter any message: a test scans the field names.

## Schema registration (M7-2)

Schemas enter the registry only through `./gradlew :contracts:registerSchemas` (run in `contracts/`) or its wrappers `scripts/register-schemas.ps1` (`-RegistryUrl`, `-DryRun`, `-RequireRegistry`) and `scripts/register-schemas.sh` (env `REGISTRY_URL`, `DRY_RUN`, `REQUIRE_REGISTRY`). It is not a dependency of `build` or `check`, so `./gradlew build` never needs a network or a registry.

- **Registry.** Apicurio Registry 3 through its Confluent-compatible API; the URL is the ccompat root (LocalPlatform: `https://<host>/apis/ccompat/v7`). Set it with `-PregistryUrl=...` or the env `TATUDAKI_SCHEMA_REGISTRY_URL` (the property wins). An optional bearer token comes only from the env `TATUDAKI_SCHEMA_REGISTRY_TOKEN` (never a Gradle property, never printed). Plain `http` is accepted only for `localhost` and `127.0.0.1`.
- **Dry run.** Without a URL (or with `-PdryRun=true`) the task validates the local protos, prints the 5 subjects it would register with the SHA-256 of each schema text, makes no network call and exits 0. `-PrequireRegistry=true` (CI) turns the missing URL into a failure.
- **Subjects.** `<topic>-value` for the 5 topics (the table is `Topics.kt`), each with `BACKWARD_TRANSITIVE` set by the step. The schema sent is the `.proto` source of the message's file from `proto/` (type `PROTOBUF`). Imported files are registered first as reference subjects (each also with `BACKWARD_TRANSITIVE`) named by import path (`tatudaki/contracts/v1/envelope.proto`, `product.proto`, `plan.proto`, `google/protobuf/timestamp.proto`) and passed as `references`.
- **Order.** Read and validate the local protos, set the compatibility level (`BACKWARD_TRANSITIVE`) per subject, then register leaf first (references before the subjects that import them). A subject whose text equals the latest registered version, and whose stored references (read from the registry's `latest` response) equal the latest registered versions of its imports, is skipped, so registering twice makes no new version. A subject with identical text but stale references (for example a topic left on an older reference version by a run that failed later) is registered again with the current references. Changed text is registered and the registry enforces compatibility: an incompatible change is refused with HTTP 409, and the step stops at that subject, naming it with the registry's `error_code` and `message` and listing what was registered before it. There is no separate pre-registration compatibility check, because Apicurio's compatibility endpoint rejects schemas with references (HTTP 422). Known limit: a refusal can leave earlier subjects registered (partial registration); running the step again is safe and idempotent. Topic subjects reference the latest version of each reference. Well-known imports (`google/protobuf/*`) are not registered or referenced (the registry has them built in). Registry failures print the registry's `error_code` and `message`.
- **Clients.** Producers and consumers never auto-register: Python looks up the latest version of `<topic>-value` and never registers (hand-written Confluent framing in `scripts/roundtrip/live_python.py`: magic byte 0, 4-byte big-endian schema id, message indexes as zigzag varints with the single index `[0]` written as one 0 byte, then the payload; it uses only `protobuf` and the standard library, because confluent-kafka's protobuf serde expects base64 `FileDescriptorProto` schemas, not the `.proto` text this step registers); the Apicurio serde with `apicurio.registry.auto-register=false` and `apicurio.registry.find-latest=true`, content ids, the 4-byte id handler, message indexes on and type ref off (Confluent framing).

## Cross-language round trip

- **Goldens (hermetic).** `src/test/resources/roundtrip/jvm/<file>.bin` (written by the JVM) and `python/<file>.bin` (written by Python) hold plain Protobuf payloads (no Confluent header) of the 5 messages, named after the proto file (`purchase_request`, `quote_request`, `buy_plan`, `quote`, `purchases_recorded`). `./gradlew build` parses the Python files and compares the JVM ones byte for byte; the `python-stubs` CI job runs `scripts/roundtrip/check_goldens.py` in an isolated virtual environment (`TATUDAKI_STUBS_DIR` points at the generated stubs, default `cava/build/generated`; locally the Gradle build also writes Python stubs to `build/generated/sources/proto/main/python`).
- **Regeneration is explicit.** Python: `python -I scripts/roundtrip/regenerate_goldens.py`; JVM: `./gradlew test -PregenerateGoldens=true`. Review the diff; CI never regenerates.
- **Live (CI job `registry`).** `scripts/roundtrip/run-live.sh` against an Apicurio service container: register, register again, check that an incompatible copy of the protos is refused at registration and the registry is unchanged, JVM writes `PurchaseRequest` and Python reads it, Python writes `BuyPlan` and the JVM reads it, unregistered schemas are refused and unknown schema ids are rejected on both clients. Locally: `TATUDAKI_SCHEMA_REGISTRY_URL=... PYTHON=<venv>/bin/python sh scripts/roundtrip/run-live.sh` (`./gradlew registryRoundTrip` is skipped without the URL, and fails with `REQUIRE_REGISTRY=true`).
