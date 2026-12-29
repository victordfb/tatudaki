# Cava Windows packaging

Everything here is built only in CI (`.github/workflows/cava-package.yml`, on `windows-latest`); no agent has run it on Windows yet. The first real result is the workflow run and its smoke test.

| File | What it does |
|---|---|
| `launcher.py` | PyInstaller entry point: `cava.app.desktop_launch.application()` (single-instance lock, first-run wizard, `--background`). |
| `bundle_manifest.py` | Pure Python. `migration_data(src_root)` lists every revision file of every `cava/core/*/infrastructure/persistence/migrations` folder plus the Alembic `env.py` and `script.py.mako`, each with its destination folder, so the bundle keeps the same relative paths as `database.MIGRATION_VERSION_LOCATIONS`. Also `HIDDEN_IMPORTS` and `EXCLUDES`. |
| `cava.spec` | One-folder build `dist/Cava/Cava.exe` (`console=False`, `upx=False`). Bundles the manifest's files, the Playwright driver (`collect_data_files("playwright")`), `tzdata` and `highspy` (`collect_all`). Uses `packaging/brand/cava.ico` when it exists, else the generated `packaging/cava.ico`. |
| `make_icon.py` | Writes `cava.ico` (256x256) from `cava.desktop.qt.tray.draw_icon_pixmap`. Run with `QT_QPA_PLATFORM=offscreen`. The icon is git-ignored. |
| `cava.iss` | Inno Setup per-user installer (`/DAppVersion=x.y.z`, output `dist/Cava-Setup-<version>.exe`). Never touches `%LOCALAPPDATA%\Cava`. Optional tasks: desktop icon and autostart (`"Cava.exe" --background` in the HKCU Run key). |

Smoke test: with `CAVA_SMOKE_TEST=1` and `CAVA_HOME=<temp folder>` the packaged `Cava.exe` runs the bundled migrations, builds the window offscreen, writes `smoke-result.txt` (`OK` or the error) in `CAVA_HOME` and exits. It does not prove the Windows platform plugin (`qwindows`); manual step 3 does.

The `AppId` GUID in `cava.iss` is fixed so a newer installer upgrades in place. Do not change it.

## Manual checklist on real Windows (Victor)

1. Download the artifact `Cava-Setup-<version>.exe` and its `.sha256`, and compare the hash.
2. On Windows 11 without Python, run it. SmartScreen warns because it is unsigned (expected): "Mais informações", then "Executar assim mesmo". No admin prompt appears. It installs under `%LOCALAPPDATA%\Programs\Cava`.
3. Start Cava. The wizard shows in pt-BR. Skip the CEP, download Chromium once (a folder `%LOCALAPPDATA%\Cava\browsers\chromium-*` appears), keep autostart off, finish. The tray icon appears and the window opens.
4. Settings screen: the CEP is empty and the prompt shows. `shipping-settings.json`, `monitoring-settings.json` and `alert-settings.json` exist in `%LOCALAPPDATA%\Cava`.
5. Enter a CEP (`01310-100`), save, quit with "Sair" in the tray, start again, and confirm the prompt is gone.
6. Enter an invalid CEP and an invalid time, and confirm the messages and that nothing is written.
7. Plan a list with the CEP empty: the notice shows and the plan uses rule or estimate shipping (after filling one rule in the JSON).
8. Close the window: it hides to the tray with the notification. Click the tray icon: it reopens. "Sair" ends the process (Task Manager).
9. Launch a second copy while the first runs: a message shows and no second process stays.
10. Enable "Iniciar com o Windows" in Settings, sign out and in: Cava starts in the tray without the window (`--background`). Disable it and confirm the Run key value is gone.
11. Save 3 lists, install a newer build over the running app: the installer closes Cava, the app starts, the 3 lists are there, and no wizard shows. Risk: `CloseApplications=yes` asks a tray-only app to close and may not be able to end it (no window to receive the close), so the installer can report files in use; if so, end Cava from the tray ("Sair") first and note it.
12. Remove Chromium's folder, start Cava: the banner shows and "Baixar o navegador" in Settings restores it.
13. Trigger a Windows toast alert once (the M3-2 note says it was never run on Windows).
14. Uninstall from Windows Settings: the program folder, Start Menu entry and Run value disappear. `%LOCALAPPDATA%\Cava` stays.
15. Repeat steps 2 to 4 under a user name with an accent (for example `João`).
