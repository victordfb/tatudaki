# store

Kotlin + Spring Boot web store, split into the Gradle modules `core`, `bff-web`, `api-relay-grpc` and `app`; created in #40 [M4-2].

## Modules

| Module | Role | Depends on |
|---|---|---|
| `core` | bounded contexts (`catalog`, `pricing`, `servicearea`, `ordering`, `procurement`, `fulfillment`, `notification`, `admin`, `reporting`, `integration`) and `sharedkernel`, each with `domain`, `application`, `infrastructure` under `com.tatudaki.store.<context>`; kediatR mediator, Arrow `Either`, JPA, Flyway | nothing |
| `bff-web` | Spring MVC entry module (web stack arrives in #41) | `core` |
| `api-relay-grpc` | gRPC entry module, empty until #71 | `core` |
| `app` | Spring Boot application, the only module with a `bootJar` | all three |

Entry modules only dispatch commands and queries through the mediator. A Gradle task (`verifyModuleDependencies`, part of `check`) fails the build when an entry module depends on anything but `core`.

## Commands

Run them in `store/`:

```
./gradlew build
./gradlew :app:bootRun --args=--spring.profiles.active=dev
```

## Environment variables

| Variable | Meaning |
|---|---|
| `STORE_DB_URL` | JDBC URL; `dev` defaults to `jdbc:postgresql://localhost:5432/tatudaki_store_dev`, `prod` requires it |
| `STORE_DB_USER` | defaults to `tatudaki_store_dev` (`dev`) or `tatudaki_store` (`prod`) |
| `STORE_DB_PASSWORD` | no default; read it from `deploy/.env` |
| `SERVER_PORT` | defaults to 8080 |
| `REQUIRE_DOCKER` | `true` makes a missing Docker daemon fail the build instead of skipping the Testcontainers tests (CI sets it) |

No profile is active by default and the app does not start without one. There is no H2: development uses LocalPlatform PostgreSQL, tests use Testcontainers.

## Docker

Repository, Flyway and mediator integration tests run on a Testcontainers PostgreSQL. Without a Docker daemon they are reported as skipped.

## Versions

Gradle 9.9.4, Spring Boot 4.2.1, Kotlin 2.5.0, Java release 17 (CI runs JDK 21), kediatR 4.4.0, Arrow 2.4.0, ArchUnit 1.5.1, Kotest 6.3.0. They live in `gradle/libs.versions.toml`.

## Baseline slice

The `integration` context holds a one-table slice (`baseline_marker`, migration `V1__baseline.sql`) that proves mediator, JPA and Flyway end to end. Remove it when a real table replaces it. `V2__integration_event_store.sql` adds the integration-event store (`integration_event`) and the inbound ledger (`processed_inbound_message`), written with `JdbcClient` (M7-3).

## First run checklist

1. `deploy/create-databases.ps1` has run (#39).
2. `export STORE_DB_PASSWORD=<tatudaki_store_dev password from deploy/.env>`, and `STORE_DB_URL` when the host is not localhost.
3. `./gradlew :app:bootRun --args=--spring.profiles.active=dev`.
4. The log says "Successfully applied 1 migration".
5. `curl localhost:8080/actuator/health` answers `{"status":"UP"}`.
6. Running it again applies no migration.
