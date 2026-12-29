# TatuDaki

Product document: [docs/product.md](docs/product.md) (problem, language, architecture, rules, decisions). Work items: GitHub milestones and issues of `victordfb/tatudaki`; issue titles carry a roadmap id such as `[M1-3]`.

## Development Pipeline

- **Base branch:** `main`. Work on a branch per issue, open a PR, merge it with a merge commit (no squash).
- **Labels:** component (`cava`, `store`, `relay`, `contract`, `platform`) + type (`type:feature`, `type:chore`, `type:bug`, `type:epic`) + size (`size:S|M|L`) + priority (`priority:high|medium|low`). Epics link their issues as sub-issues; "Depends on" is also recorded as GitHub "blocked by".
- **GitHub Project:** "TatuDaki" #3 — https://github.com/users/victordfb/projects/3 (Status Todo/In Progress/Done, Size S/M/L, Priority P0/P1/P2 = high/medium/low). Every new issue is added to it with Size and Priority set from its labels.
- **Commit messages:** first line `feat:`, `fix:` or `chore:` + description; exactly one blank line; last line the issue number (`#12`). Never any `Co-Authored-By` or other trailer or attribution line, in commits or PR bodies.
- **Language:** English for code, issues and docs; pt-BR for the UI.

## Monorepo layout and commands

| Path | What | Build / test |
|---|---|---|
| `cava/` | Python 3.15 desktop app (PySide6, PyInstaller), no CLI | `uv run pytest`, `uv run ruff check`, `uv run mypy`, `uv run lint-imports` (run in `cava/`); `uv run playwright install chromium` once for the tests marked `browser`; `uv run pytest -m live -k kabum` (or `-k pichau`, `-k terabyte`, `-k mercado_livre`, `-k amazon_br`, `-k magazine_luiza`) reads the real site and runs only when asked for; `CAVA_COVERAGE_DATABASE=<file> uv run pytest -m coverage_report -s` prints the coverage report of `validation/validation-list.csv` from the local database and runs only when asked for; the Windows installer is built only in CI (`.github/workflows/cava-package.yml`, `uv sync --locked --group build`, `uv run pyinstaller packaging/cava.spec`, `iscc packaging\cava.iss`) |
| `store/{core,bff-web,api-relay-grpc,app}` | Kotlin + Spring Boot web store | `./gradlew build` (ArchUnit, Testcontainers and the Cucumber + Playwright E2E included), `./gradlew :bff-web:test`, `./gradlew :app:e2eTest`, `./gradlew :app:bootRun --args=--spring.profiles.active=dev` |
| `relay/` | Kotlin + Spring Boot relay (store gRPC <-> Kafka) | `./gradlew build` |
| `contracts/` | Protobuf contracts (`tatudaki.contracts.v1`), Gradle included build | `buf lint`, `buf breaking`, `buf generate`, `./gradlew :contracts:registerSchemas` |
| `deploy/` | Compose project `tatudaki`, provisioning and release scripts | `deploy/create-databases.ps1`, `deploy/release.ps1` |

The `cava/` commands exist since M1-1, the `store/` commands since M4-2 (run them in `store/`; the Testcontainers tests are skipped without a Docker daemon, and CI sets `REQUIRE_DOCKER=true`) and `./gradlew build` in `contracts/` since M7-1 (`./gradlew :contracts:registerSchemas` since M7-2). The others are planned and come with M7-5 and ML-3.

## Rules specific to this project

- **No H2.** Development uses LocalPlatform PostgreSQL (`tatudaki_store_dev`); tests use Testcontainers. This overrides the global stack line.
- **Store frontend:** Spring MVC + Thymeleaf + htmx + Alpine.js + Tailwind (not jQuery, not React).
- **Mediators:** Cava uses `mediatr` behind its own dispatch port with an in-house `Result`; the store uses kediatR with Arrow `Either`.
- **Contracts:** Protobuf only; add fields, never reuse numbers; no customer CEP, address or personal data in any message.
- **Topics:** `tatudaki.purchase-requests`, `tatudaki.quote-requests`, `tatudaki.cava.buy-plans`, `tatudaki.cava.quotes`, `tatudaki.cava.purchases-recorded`.
- **Deployment:** everything except Cava runs in the Compose project `tatudaki` on the `localplatform` network, exposed through a Cloudflare Tunnel; Cava is a native Windows app.
