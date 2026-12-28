# store

Kotlin + Spring Boot web store, split into the Gradle modules `core`, `bff-web`, `api-relay-grpc` and `app`; created in #40 [M4-2].

## Modules

| Module | Role | Depends on |
|---|---|---|
| `core` | bounded contexts (`catalog`, `pricing`, `servicearea`, `ordering`, `procurement`, `fulfillment`, `notification`, `admin`, `reporting`, `integration`) and `sharedkernel`, each with `domain`, `application`, `infrastructure` under `com.tatudaki.store.<context>`; kediatR mediator, Arrow `Either`, JPA, Flyway | nothing |
| `bff-web` | Spring MVC entry module: Thymeleaf pages, layouts, assets, formatters, error pages (#41) | `core` |
| `api-relay-grpc` | gRPC entry module, empty until #71 | `core` |
| `app` | Spring Boot application, the only module with a `bootJar` | all three |

Entry modules only dispatch commands and queries through the mediator. A Gradle task (`verifyModuleDependencies`, part of `check`) fails the build when an entry module depends on anything but `core`.

## Commands

Run them in `store/`:

```
./gradlew build
./gradlew :app:bootRun --args=--spring.profiles.active=dev
```

`./gradlew :bff-web:test` runs the view-model and MVC slice tests (no Docker); `./gradlew :app:e2eTest` runs the Cucumber + Playwright suite (Docker and Chromium needed).

## Environment variables

| Variable | Meaning |
|---|---|
| `STORE_DB_URL` | JDBC URL; `dev` defaults to `jdbc:postgresql://localhost:5432/tatudaki_store_dev`, `prod` requires it |
| `STORE_DB_USER` | defaults to `tatudaki_store_dev` (`dev`) or `tatudaki_store` (`prod`) |
| `STORE_DB_PASSWORD` | no default; read it from `deploy/.env` |
| `SERVER_PORT` | defaults to 8080 |
| `STORE_ADMIN_USERNAME`, `STORE_ADMIN_PASSWORD_HASH` | admin account, see "Admin account"; no defaults |
| `REQUIRE_DOCKER` | `true` makes a missing Docker daemon fail the build instead of skipping the Testcontainers tests (CI sets it) |

No profile is active by default and the app does not start without one. There is no H2: development uses LocalPlatform PostgreSQL, tests use Testcontainers.

## Docker

Repository, Flyway and mediator integration tests run on a Testcontainers PostgreSQL. Without a Docker daemon they are reported as skipped.

## Versions

Gradle 9.9.4, Spring Boot 4.2.1, Kotlin 2.5.0, Java release 17 (CI runs JDK 21), kediatR 4.4.0, Arrow 2.4.0, ArchUnit 1.5.1, Kotest 6.3.0, Tailwind 4.3.5, htmx 2.0.11, Alpine.js 3.17.6, Cucumber 8.1.0, Playwright 1.66.1. They live in `gradle/libs.versions.toml`.

## Baseline slice

The `integration` context holds a one-table slice (`baseline_marker`, migration `V1__baseline.sql`) that proves mediator, JPA and Flyway end to end. Remove it when a real table replaces it. `V2__integration_event_store.sql` adds the integration-event store (`integration_event`) and the inbound ledger (`processed_inbound_message`), written with `JdbcClient` (M7-3).

## Admin account

`/admin/**` needs a form login (M4-5, #43). One account, from configuration, with no default:

| Variable | Meaning |
|---|---|
| `STORE_ADMIN_USERNAME` | the admin username |
| `STORE_ADMIN_PASSWORD_HASH` | BCrypt hash, `{bcrypt}$2a$12$...` (a bare BCrypt hash also works) |

Generate the hash (the password is read from stdin or a console prompt, never stored or logged; at most 72 bytes, longer ones are rejected). Do not use `echo pw |`, it lands in the shell history; use `read -rs PW; printf %s "$PW" | ./gradlew -q :app:hashAdminPassword; unset PW`. Then export the printed line as `STORE_ADMIN_PASSWORD_HASH` (single-quote it in the shell, it holds `$`). With either variable missing the app starts, logs one warning and every login fails. Nothing is committed and no example file lists a value (`deploy/.env.example` is read by `create-databases.ps1`, so the two variables are not added there).

- Lockout: 5 failed logins within 15 minutes lock login for everybody until the oldest of them is 15 minutes old (`tatudaki.admin.lockout.max-failures` and `window`); a success resets the count.
- Session: idle timeout 30 minutes, cookie `TATUDAKI_SESSION` (HttpOnly, SameSite Lax, Secure except under the `dev` profile), CSRF token on every admin POST (htmx sends it through `hx-headers` in the admin layout).
- Audit: `/admin/audit` lists the latest 50 entries of the append-only `audit_event` table (`V3__audit_event.sql`). A new admin action is an `AdminCommand` whose handler calls `AuditRecorder.record` in its transaction; a test rule fails otherwise.
- Security code is in `bff-web` package `security`; credential, lockout and audit logic is in core `admin`.

## First run checklist

1. `deploy/create-databases.ps1` has run (#39).
2. `export STORE_DB_PASSWORD=<tatudaki_store_dev password from deploy/.env>`, and `STORE_DB_URL` when the host is not localhost.
3. `./gradlew :app:bootRun --args=--spring.profiles.active=dev`.
4. The log says "Successfully applied 1 migration".
5. `curl localhost:8080/actuator/health` answers `{"status":"UP"}`.
6. Running it again applies no migration.

## Web layer

`bff-web` renders server-side pages with Thymeleaf and the Layout Dialect.

- Layouts: `templates/layout/storefront.html` and `templates/layout/admin.html`. A page declares `layout:decorate="~{layout/storefront}"`, fills `layout:fragment="content"` and may fill `head-extras`, `header-extras` and `scripts`. The title is `<page title> · TatuDaki`, or `TatuDaki` alone. Declare `layout:fragment="head-extras"` in the page `<body>`; declaring it inside the page's own `<head>` renders it twice.
- Text: every visible string lives in `src/main/resources/i18n/web.properties` (pt-BR, UTF-8) and templates use `#{key}` only. The locale is fixed to pt-BR whatever `Accept-Language` says.
- Formatting: `${@format.money(price)}` gives `R$ 9.499,00`, `${@format.date(value)}` gives `dd/MM/yyyy` and `${@format.dateTime(instant)}` gives `dd/MM/yyyy HH:mm` (instants in `America/Sao_Paulo`); null shows an em dash. View models use `PtBrFormatter` directly.
- Assets: htmx and Alpine.js are WebJars served from `/webjars/**` (no CDN). Tailwind v4 is compiled by the Gradle task `compileTailwind` from `src/main/tailwind/app.css` with the standalone CLI (no Node), downloaded once into `bff-web/build/tools/tailwind/<version>/` and checked against `bff-web/tailwind-checksums.properties`. To change the version, edit `tailwind` in `gradle/libs.versions.toml` and the checksums from the release's `sha256sums.txt`. Tailwind only sees complete class names in templates and Kotlin sources, so never build a class name by concatenation.
- Errors: Boot's error controller renders `templates/error/{404,4xx,5xx}.html` (and `error.html`) in the storefront layout with no message or stack trace; htmx requests get the `fragments/error-body :: error` fragment only. Controllers turn an `AppError` into a status with `AppErrorStatus`.
- Packages: `config`, `format`, `feature`, `error`, `page`, `design` (dev-only mockups), `security`. Never name one `domain`, `application` or `infrastructure` (the layered ArchUnit rule matches those names anywhere).
- Design system (M4-4): tokens in the `@theme` block of `src/main/tailwind/app.css`, fragments in `templates/components/`, reference and the Tech Lead review checklist in [`bff-web/DESIGN.md`](bff-web/DESIGN.md). Mockups are served only with the `dev` profile: `./gradlew :app:bootRun --args=--spring.profiles.active=dev`, then open `/design`, `/design/home`, `/design/product`, `/design/checkout`, `/design/components` and `/design/admin`. Under `prod`, no profile or `test` they answer 404. The E2E suite runs axe-core (WebJar on the `e2eTest` classpath only) on these pages and writes screenshots to `app/build/design-screenshots/`.

## Feature toggles

Optional web components are off by default and switched with `tatudaki.web.<feature>.enabled=true` (names match `[a-z][a-z0-9-]*`; anything else fails at startup).

- A component is guarded with `@ConditionalOnWebFeature("<feature>")`.
- A template region is guarded with `th:if="${@features.enabled('<feature>')}"`.
- A feature owns one package (`com.tatudaki.store.bff.web.<feature>`) and one template folder (`templates/<feature>/`).

## E2E tests

`app/src/e2eTest` holds Cucumber features (`resources/features`) and Playwright-Java glue. The suite starts the whole application on a random port against a Testcontainers PostgreSQL and drives headless Chromium. Without a Docker daemon it is skipped; with `REQUIRE_DOCKER=true` it fails. Install the browser once with `./gradlew :app:installPlaywrightChromium` (CI does this). `check` runs it.
