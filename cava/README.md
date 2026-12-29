# Cava

Cava is TatuDaki's private buying engine: a native Windows desktop app (Python 3.15, PySide6) that collects prices, plans purchases and talks to the store through Kafka. It has no command-line interface.

Prices are collected with Playwright. Install its Chromium once, and again after a Playwright upgrade (run in `cava/`):

```
uv run playwright install chromium
```

Verification commands (run in `cava/`):

```
uv run pytest
uv run ruff check
uv run ruff format --check
uv run mypy
uv run lint-imports
```

Tests marked `browser` drive that Chromium against a local server, never a real site. Leave them out with `uv run pytest -m "not browser"`.

Tests marked `live` read a real site, at Cava's polite pace. They are skipped unless the `-m` expression names `live`, so no other command here and no CI job runs them. Run one source's test when you want to check its connector against the site:

```
uv run pytest -m live -k kabum
uv run pytest -m live -k pichau
uv run pytest -m live -k terabyte
uv run pytest -m live -k mercado_livre
uv run pytest -m live -k amazon_br
uv run pytest -m live -k magazine_luiza
```

Amazon BR (`amazon-br`, M9-1) is registered like the other sources, but every page layout it reads is an assumption and `shipping-settings.example.json` has no row for it: add an `Amazon BR` row to your own `shipping-settings.json`, or plans that use it fail with `MissingShippingFees`.

Magazine Luiza (`magazine-luiza`, M9-2) is registered the same way, and every page layout it reads is also an assumption: add a `Magazine Luiza` row to your own `shipping-settings.json`, or plans that use it fail with `MissingShippingFees`.

## Running the app

`python -m cava.app` starts Cava. There is no command line: the only argument it reads is `--background`, which starts it in the tray without the window (autostart uses it); anything else is ignored. A second launch while Cava runs shows a message and exits (a lock file `cava.lock` in the data folder; a crashed run's lock is reclaimed). The data folder is `%LOCALAPPDATA%\Cava` on Windows and `~/.local/share/cava` elsewhere; the `CAVA_HOME` environment variable replaces it. It holds `cava.db`, `browser-profiles/` and three hand-edited files: `monitoring-settings.json` and `alert-settings.json` (a missing one means the defaults) and `shipping-settings.json` (a missing one starts the first-run wizard; a malformed one disables planning). The command opens the window (PySide6, `cava.desktop.qt`) and starts the monitoring schedule. Closing the window hides it to the tray so the five daily runs continue; only "Sair" in the tray menu stops them. Where the platform has no system tray, closing minimizes the window instead.

The "Fila de revisão" screen answers the "is this the same product?" questions of `IdentifyProduct`. The "Fontes" screen shows each source's health, runs one source now ("Executar agora") and opens a visible browser on that source's own profile folder ("Abrir navegador", the Chromium that `playwright install chromium` downloads) so a person can clear a human check by hand; close that browser before running the source again. Its other tabs enter coupons and cashback rules by hand. Opening the browser was not checked on a real Windows machine.

## Coverage report

`validation/validation-list.csv` is a list of 50 invented parts in the shopping-list format. The `CoverageReport` query tells, for each line, on which sources a linked offer fresh enough for a plan exists, and how many listings wait for review. It only reads: it never collects, identifies or creates anything, so the numbers are as good as the data already collected and identified (run `IdentifyProduct` after `CollectOffers`; until then the coverage is low).

The tests marked `coverage_report` print that report for the committed list. They are skipped unless the `-m` expression names `coverage_report`. They read a local database that already holds collected data, opened read-only and never migrated or created:

```
CAVA_COVERAGE_DATABASE=<path of the SQLite file> uv run pytest -m coverage_report -s
```

`CAVA_VALIDATION_LIST` names another list file, and `CAVA_COVERAGE_REPORT_FILE` a path where the report is also written. The test fails, with what to set, when `CAVA_COVERAGE_DATABASE` is missing or the file does not exist.

## Shipping settings

Shipping rules and estimates are not built in: they live in a JSON file loaded by `cava.app.shipping_settings` (`load_shipping_settings`). `shipping-settings.example.json` shows the keys with a fake postcode (`00000000`) and made-up values; it is an example, not real prices.

```json
{
  "workshop_cep": "00000000",
  "rules": [
    {"source": "Pichau", "fee_per_order": "29.90", "free_from": "500.00"},
    {"source": "Kabum", "fee_per_item": "10.00"}
  ],
  "estimates": [
    {"source": "Terabyte", "fee": "45.00", "handling_business_days": 0, "shipping_business_days": 6}
  ]
}
```

- `workshop_cep`: the workshop postcode, exactly 8 digits, or `""` (empty string, key still required) when it is not filled in yet: Cava then plans without quotes, uses each source's rule or estimate and shows a notice with a button to Settings. It is the only destination of a shipping quote: Cava reads each site's shipping calculator for the baskets of a plan and this CEP, and keeps the quote for 24 hours. A site whose calculator cannot be read keeps its rule or estimate.
- `rules`: one entry per source with either `fee_per_order` or `fee_per_item` (a decimal string, never both or neither) and an optional `free_from` threshold (decimal string).
- `estimates`: one entry per source with `fee` (decimal string), `handling_business_days` and `shipping_business_days` (integers of 0 or more, both required; `0` handling means the shipping days already include handling). An estimate's fee is used only when the source has no quote or rule, and its shipping days mark the arrival as estimated.
- Both lists may be empty. A source with no quote, rule or estimate is refused when a plan would buy there; a source name must be one of the registered sources.

## First run and settings

The first start (no `shipping-settings.json` in the data folder) opens a wizard in pt-BR before the window: the data folder, the workshop CEP (optional), the Chromium download (packaged app only, once, into `<data>\browsers`) and two options (Windows notifications, autostart). Finishing writes the three settings files (`rules` and `estimates` start empty; the example's made-up fees are never copied). Closing the wizard with X exits and writes nothing, so it shows again next time. An existing data folder never sees the wizard again.

The "Configurações" screen edits the workshop CEP (`01310-100` is stored as `01310100`; an empty CEP is allowed), the run times, the Windows notification channel and "Iniciar com o Windows" (packaged app on Windows only). It shows the alert thresholds and the Kafka state ("desativado") as read-only, opens the data folder and `shipping-settings.json` (rules and estimates stay edited in the file), and has "Baixar o navegador" when Chromium is missing. Saves are validated and atomic; a change applies after "Sair" in the tray and a new start. When Chromium is missing in the packaged app the window shows a banner.

`CAVA_SMOKE_TEST=1` is the one environment switch for CI: it builds the runtime on `CAVA_HOME`, builds the window offscreen without a tray, writes `smoke-result.txt` (`OK` or the error) and exits.

## Packaging

The Windows build is `Cava-Setup-<version>.exe`, a per-user Inno Setup installer around a PyInstaller one-folder build (no admin rights, no Python needed). It is built by the workflow `.github/workflows/cava-package.yml` on `windows-latest` (manual dispatch with a `version`, or a `cava-v*` tag) and uploaded as an artifact with a `.sha256`; nothing is published to a release and nothing is signed, so Windows SmartScreen warns on first run ("Mais informações", then "Executar assim mesmo"). Chromium is not bundled: the app downloads it into `%LOCALAPPDATA%\Cava\browsers`. The data folder survives upgrades and uninstall. To build locally on Windows: `uv sync --locked --group build`, `uv run python packaging/make_icon.py`, `uv run pyinstaller packaging/cava.spec --noconfirm --distpath dist --workpath build/pyinstaller`, then `iscc /DAppVersion=1.2.3 packaging\cava.iss`. See `packaging/README.md` for how the pieces fit and the manual Windows checklist. PyInstaller is in the `build` dependency group only.

## Monitoring schedule

Cava follows prices without anyone pressing a button: five times a day, at 08:00, 11:00, 14:00, 17:00 and 20:00 (America/Sao_Paulo), a monitoring run collects the watched products, the saved lists and the open purchase lists, identifies what it collected and gives each saved list a new plan. A list marked "para comprar" keeps its plan versions: the new plan becomes the next version only when it matters (1% or R$ 50.00 of the real total, an offer or coupon that stopped being valid, or a change in the deadline or in what can be bought); otherwise it is dropped and the Current plan stays. A plan made for a purchase list first reads again the offers older than 2 h (`build_offer_refresher`, passed to `build_mediator` as `offer_refresher`; built by `cava.app.desktop_launch`). The times live in a JSON file loaded by `cava.app.monitoring_settings` (`load_monitoring_settings`); `monitoring-settings.example.json` shows the default. Without a file the default is used; a file that cannot be read or is invalid is an error. When the app starts after a run time was missed, one catch-up run starts; a run that comes due while another is going is recorded as skipped. Every run, skipped ones included, stays in the history for good (`ListMonitoringRuns`). The scheduler is built with `build_scheduler(mediator, clock)` and the desktop starts it at launch and stops it on "Sair".

## Alerts

Cava keeps an in-app list of alerts (`ListAlerts`, `MarkAlertSeen`) and also sends each new alert to the enabled external channels. Alerts come from two places. Plan alerts: "New plan ready" when a list is first marked "para comprar", "New plan version" (one per version) when a re-plan matters, "Deadline not met" and "Plan incomplete" while the Current plan has that problem (raised through `ReportPlanState`). Connector alerts: when a source becomes Failing ("Connector stopped working: Pichau") or Blocked ("Mercado Livre needs a human check") after a monitoring run, one alert is raised, and not another while the problem lasts; when the source recovers the alert is cleared. An alert is stored before it is sent, and a channel that fails never hides it: the failure is kept with the alert's deliveries. The one external channel is a Windows notification (a toast through `powershell.exe`, standard library only, registered only on Windows). The channels live in a JSON file loaded by `cava.app.alert_settings` (`load_alert_settings`): `{"enabled_channels": ["windows"]}` is the default (`alert-settings.example.json`), `[]` means the in-app list only. A missing file means the default; a file that cannot be read, is invalid or names an unknown channel is an error. The toast was written without a Windows machine to run it on, so check it once on Windows. The database has its own `alerts` migration folder (`cava.core.alerts.infrastructure.persistence.migrations`), which the packaging must bundle like the other branches. The desktop passes the channels built by `build_alert_channels(settings)`.

## Watchlists and price alerts

A person can watch products (`AddWatchlistItem` with an EAN, MPN or brand and model, and an optional target price; `SetWatchlistTarget`, `RemoveWatchlistItem`, `ListWatchlists`). After each completed or partially failed monitoring run Cava raises alerts through the alerts of the section above: a saved list at least 3% cheaper than its reference total (the last total that alerted, else its oldest complete plan's), a watched item strictly below its target or below its lowest price of the last 90 days (it needs 14 days of history), and a newly verified coupon that lowers a saved list. The same condition never alerts twice while it holds, and the alert is cleared when it stops holding. The thresholds are constants (`AlertThresholds`). The alert titles are in Portuguese. `build_mediator` runs the connector listener and the watchlist listener after each run through a `CompositeRunListener`; an explicit `run_listener` replaces both. The database has its own `watchlists` migration folder (`cava.core.watchlists.infrastructure.persistence.migrations`), which the packaging must bundle like the other branches. The screens come with #36, and nothing in the running app calls the commands yet.
