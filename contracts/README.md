# contracts

Protobuf contracts of package `tatudaki.contracts.v1`; created in #68 [M7-1]. `calendar/br-national-holidays-2026-2030.json` is the shared Brazilian national-holiday fixture (B2): Cava (#2) and the store (#58) test their calendars against it.

## Layout

- `proto/tatudaki/contracts/v1/`: `envelope.proto`, `product.proto` (`ProductIdentifier`, `Line`), `purchase_request.proto`, `quote_request.proto`, `plan.proto` (types shared by plans and quotes), `buy_plan.proto`, `quote.proto`, `purchases_recorded.proto`, `relay_gateway.proto` (gRPC `RelayGateway`).
- Every top-level message has `Envelope envelope = 1` (`message_id`, `occurred_at`, `producer`). `message_id` is the consumer's idempotency key: a repeated one has no effect.
- `buf.yaml` (lint `STANDARD`, breaking `FILE`; the only lint exception is an inline `buf:lint:ignore SERVICE_SUFFIX` in `relay_gateway.proto`, because the service is named `RelayGateway`), `buf.gen.yaml` (Python plugin pinned to `v37.1`, protoc 37.1, the line of Java protobuf 4.37.1; its Python runtime is `protobuf` 7.37.1, so stubs need `protobuf>=7.37.1,<8`), `scripts/generate-python.{sh,ps1}`.
- A standalone Gradle build (`settings.gradle.kts`, `build.gradle.kts`, `gradle/libs.versions.toml`) that generates Java, gRPC-Java and gRPC-Kotlin classes. The store and the relay use it with `includeBuild("../contracts")`. `registerSchemas` (#69) will live in this build.

## Topics and keys

| Topic | Message | Kafka key |
|---|---|---|
| `tatudaki.purchase-requests` | `PurchaseRequest` | `request_id` (batch id) |
| `tatudaki.quote-requests` | `QuoteRequest` | `quote_request_id` |
| `tatudaki.cava.buy-plans` | `BuyPlan` | `request_id` (batch id) |
| `tatudaki.cava.quotes` | `Quote` | `quote_request_id` |
| `tatudaki.cava.purchases-recorded` | `PurchasesRecorded` | `request_id` (batch id) |

Gateway `payload` fields hold plain Protobuf bytes of the topic's message; the relay adds the Confluent framing (#69).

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
