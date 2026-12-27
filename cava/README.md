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
```
