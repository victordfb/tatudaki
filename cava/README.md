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

- `workshop_cep`: the workshop postcode, exactly 8 digits. It is the only destination of a shipping quote: Cava reads each site's shipping calculator for the baskets of a plan and this CEP, and keeps the quote for 24 hours. A site whose calculator cannot be read keeps its rule or estimate.
- `rules`: one entry per source with either `fee_per_order` or `fee_per_item` (a decimal string, never both or neither) and an optional `free_from` threshold (decimal string).
- `estimates`: one entry per source with `fee` (decimal string), `handling_business_days` and `shipping_business_days` (integers of 0 or more, both required; `0` handling means the shipping days already include handling). An estimate's fee is used only when the source has no quote or rule, and its shipping days mark the arrival as estimated.
- Both lists may be empty. A source with no quote, rule or estimate is refused when a plan would buy there; a source name must be one of the registered sources.
