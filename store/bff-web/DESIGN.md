# TatuDaki design system (M4-4)

Status: pending Tech Lead approval of the mockups (issue #42 stays open until an explicit approval comment).

## Review checklist for the Tech Lead

1. Open `/design/home`, `/design/product`, `/design/checkout` with `./gradlew :app:bootRun --args=--spring.profiles.active=dev` (or use the CI artifact `design-screenshots`) at desktop and phone width.
2. Armadillo mark and wordmark: recognizable, friendly, trustworthy; favicon at 16 px.
3. Palette and tone: warm brown/sand, green only for PIX/positive; reads as a serious store, not a gamer shop (confirm the direction, it is the biggest taste call).
4. Type scale and spacing: readable, enough air; the price is the clearest thing on the card and the page.
5. "Sob encomenda" badge and the delivery-range sentences: wording and prominence match the legal intent (deadline stated before purchase).
6. CEP: header indicator, first-visit prompt (dismissible, not blocking), "Entregamos no seu CEP" / "Ainda não entregamos no seu CEP".
7. Checkout: deadline checkbox text, not pre-ticked, error state, PIX total.
8. Components gallery (`/design/components`) and admin mock (`/design/admin`): nothing missing for the M5/M6/admin pages.
9. Keyboard pass: Tab through each page, open/dismiss the prompt with Escape, tick the checkbox with Space.
10. Approve (or list changes) with an explicit comment on #42; only that comment closes the issue.

## URLs (dev profile only)

`/design` (index), `/design/home`, `/design/product`, `/design/checkout`, `/design/components`, `/design/admin`. The controller is `@Profile("dev")`: under `prod`, no profile or `test` these paths answer 404. All data on them is illustrative.

## Direction

Warm, earthy and trustworthy: the armadillo's shell (casco) in brown, sand backgrounds, green reserved for PIX and positive states, a calm and plain style. The buyer pays by PIX for a built-to-order PC and must trust the stated deadline.

## Tokens

Tailwind v4 is CSS-first: tokens are the `@theme` block of `src/main/tailwind/app.css` (no `tailwind.config`). The default palette is cleared (`--color-*: initial`), so only these colours exist as utilities.

| Token (`--color-…`) | Hex | Role |
|---|---|---|
| `paper` | #FBF8F3 | page background |
| `surface` | #FFFFFF | cards, inputs, text on filled colours |
| `sand-100` / `sand-200` | #F1E8DC / #E9DCCB | muted panels, table head / text on dark bars |
| `edge` | #8A7B6E | control borders (non-text, at least 3:1) |
| `line` | #D9CBB9 | decorative dividers only |
| `ink-900` / `ink-700` / `ink-600` | #231B16 / #4A3F37 / #5E5249 | text / secondary text / muted text (lowest allowed text colour) |
| `shell-100` / `shell-700` / `shell-800` | #F6E6D8 / #7C3A12 / #5F2A0B | primary tint / primary (button, links, focus ring) / hover |
| `pix-50` / `pix-700` / `pix-800` | #E6F4EC / #0B6B3A / #0A5430 | PIX price and positive |
| `danger-50` / `danger-700` / `danger-800` | #FDECEC / #9B1C1C / #7F1616 | errors |
| `warn-50` / `warn-900` / `warn-edge` | #FFF3D6 / #6B3F00 / #A86A00 | warnings, "ainda não entregamos" (edge is non-text) |
| `info-50` / `info-800` | #E8F1FA / #1E4A7A | information |

Type scale (rem, 1.2 steps): `xs` 0.8125, `sm` 0.875, `base` 1, `lg` 1.125, `xl` 1.375, `2xl` 1.75, `3xl` 2.25, `4xl` 3. Body text is never below `sm`; `xs` is for fine print. Font: system stack only (`--font-sans`), no `@font-face`. Spacing keeps Tailwind's 4 px grid; the rhythm is 4/8/16/24/32/48/64 px (`1/2/4/6/8/12/16`). Radius `sm` 0.25, `md` 0.5, `lg` 0.75 rem; `shadow-card`; container `max-w-page` (72 rem). Base layer: body colours, heading sizes, link colour, a 3 px `shell-700` focus ring, `[x-cloak]`, `prefers-reduced-motion`.

## Contrast (WCAG 2.x AA, relative luminance)

| Pair | Ratio | Need |
|---|---|---|
| ink-900 on paper / surface | 15.99 / 16.94 | 4.5 |
| ink-700 on paper | 9.64 | 4.5 |
| ink-600 on paper / surface / sand-100 / shell-100 | 7.13 / 7.56 / 6.23 / 6.20 | 4.5 |
| surface on shell-700 (primary button) | 8.50 | 4.5 |
| surface on shell-800 (hover) | 11.52 | 4.5 |
| shell-700 on paper / surface / sand-100 (links) | 8.02 / 8.50 / 7.01 | 4.5 |
| shell-800 on shell-100 | 9.45 | 4.5 |
| surface on pix-700 | 6.61 | 4.5 |
| pix-700 on pix-50 / pix-800 on pix-50 | 5.83 / 7.97 | 4.5 |
| danger-700 on danger-50 / danger-800 on danger-50 | 7.14 / 9.06 | 4.5 |
| surface on danger-700 | 8.15 | 4.5 |
| warn-900 on warn-50 | 8.15 | 4.5 |
| info-800 on info-50 | 7.94 | 4.5 |
| ink-900 on pix-50 / warn-50 / danger-50 / info-50 / shell-100 / sand-100 | 14.93 / 15.36 / 14.83 / 14.84 / 13.90 / 13.97 | 4.5 |
| surface on ink-900 (admin bar) | 16.94 | 4.5 |
| sand-200 on ink-900 (footer) | 12.55 | 4.5 |
| edge on surface / paper / sand-100 (input borders) | 4.09 / 3.86 / 3.37 | 3 |
| shell-700 on paper (focus ring) | 8.02 | 3 |
| warn-edge on warn-50 (non-text) | 4.03 | 3 |

## Brand

The armadillo mark is an original vector drawing of simple paths: a domed shell of three bands (the bands echo PC-part layers), a pointed snout with one ear, a short tail and two feet, on a 64x64 viewBox. `static/img/tatu-mark.svg` is the favicon (own colours); `components/brand :: mark(class)` is the inline version (`currentColor`, bands in the `surface` colour). Wordmark: "Tatu" in `ink-900` plus "Daki" in `shell-700`, bold system font. Minimum size 24 px; clear space is half the mark height; never recoloured outside the palette. The mark is decorative (`aria-hidden`) beside the brand text.

## Fragments (`templates/components/`)

Call fragments with named parameters, e.g. `~{components/button :: button(label=#{key}, variant='secondary')}`; optional parameters can be omitted (fragments are declared without a signature because Thymeleaf rejects calls that omit a declared parameter). The parameters are listed in the comment at the top of each file.

| File | Fragments |
|---|---|
| `brand` | `mark(class)`, `wordmark` |
| `button` | `button`, `link` (variants primary, secondary, danger, ghost; sizes md, lg; disabled) |
| `input` | `text`, `checkbox` (no `checked` parameter by design) |
| `cep-field` | `field` |
| `price` | `pix` |
| `badge` | `onDemand`, `tone` |
| `coverage` | `served`, `notServed`, `of` |
| `delivery-range` | `delivery`, `pickup` (equal ends show one number) |
| `product-card` | `card` (takes a `ProductCardView`) |
| `alert` | `alert` (tones info, success, warn, danger) |
| `table` | `table` |
| `form-layout` | `section`, `actions` (body passed as `~{::#id}` pointing at an element of the calling template) |
| `admin-shell` | `nav`, `bar` |
| `cep-indicator` | `indicator` (id `cep-indicator`) |
| `cep-prompt` | `prompt` (non-modal region, Alpine only adds dismissal) |

Rules: literal Tailwind class names only (never concatenated); text from `web.properties` keys or caller parameters; money and dates only through `PtBrFormatter`; status is never colour alone (text plus an `aria-hidden` icon); prices and badges are plain text.

## Rules for `templates/design/`

No `style=`, `<style`, `<script`, hex or `rgb(`/`hsl(`/`oklch(` colours, arbitrary-value classes (`[`), default-palette colour utilities, and no raw `<button>`, `<input>`, `<select>`, `<textarea>`, `<table>`, `<img>`, `<svg>` or an `<a class=` styled as a button: those come from fragments. Layout utilities (`flex`, `grid`, `gap-*`, `max-w-*`, `p-*`) are fine.

## Accessibility checks

The E2E suite runs axe-core (WebJar `org.webjars.npm:axe-core`, `e2eTest` classpath only) with the tags `wcag2a`, `wcag2aa`, `wcag21a`, `wcag21aa`, `wcag22aa` and an empty allow-list on the five pages at 1280 and 375 px, and saves screenshots to `store/app/build/design-screenshots/` (CI artifact `design-screenshots`).
