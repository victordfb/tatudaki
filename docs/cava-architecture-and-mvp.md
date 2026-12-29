# Cava: Architecture and MVP Plan

> TatuDaki's private buying engine. Give it a shopping list, it finds the cheapest way to buy it.

Status: aligned with the approved decisions by M1-13 (27 Dec 2026). Where this file differs from [product.md](product.md), `product.md` wins. No choices are left open here. Letters and numbers such as B1 or Q2 are the decisions in `product.md` §8.
MVP is a **Python desktop app** that collects data by **scraping in a real browser (Playwright)**. Requests from the store, deadlines and quote mode (§10b) match `tatudaki-store-design.md`.

---

## 1. What Cava is (and is not)

**Cava does one job: find the optimal buy.** Buy, purchase and order optimization belongs to Cava and nothing else.

> **Input:** a list of items and quantities (e.g. everything needed for 3 PCs).
> **Output:** the cheapest way to buy all of it: which store or seller for each item, how many units, which coupon goes on each order, how to pay, the shipping, the cashback, and the total.

It also **monitors prices 5 times a day**, so the answer is always fresh and the team is alerted when buying gets cheaper.

**Cava is generic.** It can buy anything: PC parts, monitors, chairs, cables, packaging. It knows about prices, shipping, coupons, cashback, stock and sellers. It does **not** know what a CPU or a motherboard is.

**Not Cava's job** (belongs to the store app, TatuDaki): what to buy, which parts are compatible, which builds to sell, store prices and margins. The store app decides *what*; Cava decides *where and how* for the least money.

---

## 2. MVP shape

| Topic | MVP decision |
|---|---|
| App type | **Desktop app** (Windows), runs on our machine |
| Language | **Python** (optimization libraries, flexibility to test other connector types) |
| Data collection | **Scraping only**, through a real browser driven by **Playwright** |
| Inputs | Shopping lists from the desktop screen or a file, and **purchase and quote requests from the store, through the relay and Kafka** (§10b) |
| Alerts | **In-app + Windows notifications**, behind a pluggable alert interface |
| Architecture | **Clean architecture**, so connectors, alert channels, storage and UI can be swapped later |
| Later | When TatuDaki sells and has a site: official APIs and affiliate feeds as new connectors, other alert channels, maybe a server version |

---

## 3. Big picture

```
   Store app (TatuDaki, through the relay and Kafka) or a person
        │  shopping list: [item, quantity, alternatives, used allowed?]
        ▼
 ┌─────────────────────────── CAVA ───────────────────────────┐
 │                                                            │
 │  1. COLLECT          2. IDENTIFY         3. DISCOUNTS      │
 │  prices, stock,  ──► same product   ◄──  coupons, PIX,     │
 │  shipping rules      across sources      cashback + rules  │
 │  (Playwright)                                              │
 │        │                   │                   │           │
 │        └───────────► 4. OPTIMIZE ◄─────────────┘           │
 │                     cheapest combination of                │
 │                     sources + shipping + discounts         │
 │                            │                               │
 │  5. MONITOR: re-collect 5×/day, re-optimize, alert         │
 └────────────────────────────┼───────────────────────────────┘
                              ▼
        Buy plan: orders per store, items, coupon, payment,
        shipping, cashback, total, savings ──► a person buys
```

---

## 4. Module 1: Collect (prices, stock, shipping)

One **connector** per source. A connector knows how to read its source and turn it into standard **offers**:

| Field | Example |
|---|---|
| source / seller | `kabum` / `kabum` (or a Mercado Livre seller id) |
| product identifiers | EAN/GTIN, manufacturer part number, brand + model, title |
| price (card) / price (PIX) | 4,299.90 / 3,869.91 |
| stock, max per customer | in stock / "limite de 2 por CPF" |
| condition | new / used / refurbished / unknown (refurbished and unknown count as used) |
| url, seen_at | link and timestamp |

Plus, per source, its **shipping rules** (§7).

**First sources:** Kabum, Pichau, Terabyte, Mercado Livre. Then Amazon BR (M9-1) and Magazine Luiza (M9-2), both built (their page layouts are assumptions until observed), OLX and others. A new source works for every kind of product.

**How we collect (MVP): browser scraping with Playwright.** The app opens a real browser (Chromium), runs searches, reads product pages, and uses each site's shipping calculator with the workshop CEP, a Cava setting. Rules:
- Slow and polite: at least 3 s between pages per source, one page at a time per source, caching of pages that didn't change.
- Respect each site's terms and robots.txt. No personal data of sellers beyond what's needed (LGPD).
- A persistent browser profile per site, so cookies, CEP and (later) a logged-in buyer account survive between runs. A logged-in account also shows account coupons (e.g. Mercado Livre).
- Headless by default, visible window for debugging. When a site asks for a human check, the run stops (Blocked, below); captchas are never bypassed.

**Connector health (B5):**
Decided at the end of each run:
- **Healthy:** the last run gave plausible data, at least one result.
- **Failing:** the site changed or its data looks wrong, for example zero results where the last healthy run had some, or a run that failed without any. Its offers are stale at once and an alert is raised, instead of the optimizer using bad data.
- **Blocked:** a human check (captcha) stopped the run. An alert is raised and the next run tries again. Its last offers stay usable until they are 24 h old, unless the source was Failing before: then they stay stale.

A single price off by 10× or more from the last valid one marks only that listing as suspect, not the source. The suspect price is never used: the offer keeps the listing's previous price that is not suspect, with the time it was seen, so it goes stale after 24 h.

**Why connectors stay:** every connector implements the same interface, so the rest of Cava doesn't know *how* data was fetched. Later a connector can be replaced by an official API or affiliate feed without touching the optimizer.

---

## 5. Module 2: Identify (same product, different listings)

Generic, no category knowledge:
1. **Exact codes first:** EAN/GTIN, then brand + manufacturer part number. Codes that point to two different products link nothing and go to review.
2. **Brand + model text match** when the codes match nothing. It links by itself only when the texts are almost equal and every number and variant word (Ti, Super, Pro) agrees. Bundles and kits are ignored, except a kit that exact codes link or a product that is itself one.
3. **AI-assisted match** for what's left (a language model compares the title with the few closest known products). Optional, behind its own interface; not built.
4. **Review queue:** uncertain matches (conflicting codes, or a text close to a known product) go to a person once; the answer is remembered until the listing's codes change. A listing that resembles no product is not asked about.

**Shopping-list lines use the same codes.** A line names each item by EAN, MPN, brand and model. A known code finds the product, an unknown one creates it, and brand + model decide only when the item has no usable code. A line whose codes point to two products is rejected with the reason, and the rest of the list is planned. Every product a line accepts is watched from then on.

**Alternatives come from the caller, not from Cava.** A shopping list line can say "item A, or B, or C are all acceptable". Cava buys whichever is cheapest overall.

**Condition comes from the caller too.** Every line is **new only** by default; a line can say **used allowed**, and only then are used offers considered for it.

---

## 6. Module 3: Discounts (coupons, PIX, cashback)

| Discount type | Example | Rules stored |
|---|---|---|
| Store coupon, % off | `TATU10`: 10% off | min order, cap, eligible items/categories, expiry, stackable? |
| Store coupon, fixed value | R$ 100 off over R$ 1,500 | min order, expiry |
| Free shipping coupon | | min order, eligible items |
| Payment discount | 12% off on PIX | per store, sometimes per product |
| **Cashback** | 3% back via a cashback site or store program | %, cap, min order; **counted in the total** |
| Marketplace account coupons | Mercado Livre coupons | tied to our buyer account |

**Cashback is counted** as a reduction of the total. The plan shows it on its own line ("you pay R$ X now, R$ Y comes back later") so cash flow stays visible.

**Where coupons come from (MVP):** scraping store promo pages and coupon/cashback aggregator sites, plus coupons entered by hand (`AddCoupon`, then `VerifyCoupon` or `MarkCouponFailed`; a manual coupon starts unverified, a verification lasts 7 days, and nothing is ever deleted). `CollectCoupons` reads the registered `CouponProvider`s (M2-14: the Pichau promotions page) and stores each coupon as `scraped` and unverified with its origin and first and last seen times; a coupon already stored is only marked as seen again, never changed. Each coupon is **verified** (worked recently) or **unverified**; the plan shows the total with verified coupons and the total if unverified ones also work.

---

## 7. Shipping model

Shipping is per **order** (one per store, or per seller on marketplaces), not per item. Per source, in order of accuracy:
1. **Real quote** for the basket to the workshop CEP, read from the site's shipping calculator.
2. **Rule:** fixed fee, free above R$ X, or fee per item / weight band.
3. **Estimate table** from past orders, until real quotes exist.

**Today (M2-11):** plans from collected data choose each order group's shipping terms by basis, in fixed order: a real quote (M2-12, read from the site's calculator for the basket and valid for 24 h), else the source's **rule** (a fee per order or per item, with an optional free-shipping threshold; a per-item fee multiplies every unit of the order, extras included), else the source's **estimate** table entry (fee, handling days and shipping days). The rules and estimates come from a hand-edited settings JSON file that also holds the workshop CEP. There is no default, so a plan that could buy at a source with none of the three is refused. Every order records which basis it used, even when shipping is free. Since M2-12, `CreateBuyPlan` solves, quotes the chosen baskets for the workshop CEP, updates the fees and solves again until the quotes stop changing (at most 3 quote rounds); a source that cannot be quoted keeps its rule or estimate.

Delivery time: every collected offer has an **expected arrival date** = handling days from the estimate row + shipping days for the workshop CEP (from the quote when it states them, else from the estimate row), counted once from the next business day after the snapshot's São Paulo date. An arrival whose shipping days come from the estimate row is marked **estimated**; rules carry no days, so an arrival is not estimated only when the order group has a quote that states days and an estimate row gives the handling days. Estimated arrivals satisfy a **deadline** like any other (§10b), and without an estimate row an offer has no arrival date.

---

## 8. Module 4: Optimize (the core)

### The problem
For every line of the list, choose how many units to buy from which offer, so that:
- each line gets its full quantity (from the item or its accepted alternatives),
- only new offers are used unless the line allows used,
- no offer gives more than its stock or "max per customer" limit,
- each order pays its shipping, which depends on what's in it,
- each order uses the coupons whose rules it meets (min value, eligible items, cap, stacking),
- each order uses one payment method, the best allowed one for the total, and earns its cashback,
- **any number of orders** is allowed: the only goal is the lowest price,

and the **grand total (after cashback) is as low as possible**.

### Extra items to unlock a discount
Cava may **add or move items** to reach a free-shipping threshold or a coupon minimum, when it lowers the total. Two cases:
- **Grouping:** buying related items of the list from the same store so the order reaches the threshold (always allowed).
- **Extra units:** buying a little more than needed (e.g. one more item from the list or from a "useful extras" list the caller provides) only if the discount gained is bigger than the extra cost. Extras are always shown separately in the plan.

### How it's solved
A "basket purchase" problem, solved exactly with **mixed-integer linear programming** (free solver: HiGHS, Q2):
- integer variable: units of item *i* from offer *o*;
- yes/no variable: "order at store/seller *s* is placed" (switches on its shipping);
- yes/no variable per coupon and order, with the coupon's rules as constraints;
- thresholds (free shipping, coupon minimums) as constraints on each order's subtotal.

At TatuDaki's size (tens of items, tens of sources, hundreds of offers) it solves in under a second, and the result is provably the cheapest for the data collected.

### Exact model (for implementation)

**Sets**
- `L` shopping list lines; line `l` needs `q_l` units, accepts products `P_l`, and has `used_allowed_l`. The list may have a deadline `D`.
- `O` offers; offer `o` has product `p(o)`, condition, order group `g(o)` (a store, or a seller on a marketplace), stock/limit `u_o`.
- `M` payment methods (PIX, card...); `c_{o,m}` unit price of offer `o` paid with `m` (missing = not allowed).
- `G` order groups; group `g` has shipping terms from its rule: a fee `f_g` charged per order or per unit, an optional free-shipping threshold `T_g`, or a quote.
- `C` coupons; coupon `k` belongs to group `g(k)`, has eligible offers `E_k`, percent `r_k` or fixed value `v_k`, minimum `min_k`, cap `cap_k`, stackable flag.
- Cashback rule per group: rate `b_g`, cap `bcap_g`.

**Valid pairs:** offer `o` can serve line `l` only if `p(o) ∈ P_l`, (offer is new, or `used_allowed_l`), (offer is not stale, or the purchaser includes stale offers for this request), and (no deadline, or expected arrival `a_o ≤ D`). This last filter is constraint 10.

**Variables**
| Variable | Type | Meaning |
|---|---|---|
| `x[l,o,m]` | integer ≥ 0 | units of offer `o` bought for line `l`, paid with `m` |
| `y[g]` | 0/1 | an order is placed with group `g` |
| `w[g,m]` | 0/1 | order `g` is paid with method `m` |
| `free[g]` | 0/1 | order `g` reaches free shipping |
| `z[k]` | 0/1 | coupon `k` is used |
| `d[k]` | ≥ 0 | discount from coupon `k` |
| `cb[g]` | ≥ 0 | cashback earned on order `g` |

**Helper expressions**
- Subtotal: `S[g] = Σ c_{o,m} · x[l,o,m]` over offers of `g`.
- Eligible subtotal for coupon `k`: `S_k = Σ c_{o,m} · x[l,o,m]` over `o ∈ E_k`.
- Shipping: `ship[g] = f_g · (y[g] − free[g])` for a per-order fee, or `ship[g] = f_g · Σ_{l,o,m ∈ g} x[l,o,m] · (1 − free[g])` for a per-item fee. The MILP puts the per-item fee on each unit's objective and models the waiver with a continuous `waived_amount[g]` bounded by `f_g · Σ_{l,o,m ∈ g} x[l,o,m]` and by `f_g · most_units_g · free[g]`, where `most_units_g` is the fewer of the group's capacity and the list's maximum units.

**Constraints**
1. Demand: `q_l ≤ Σ_{o,m} x[l,o,m] ≤ q_l + extra_l` for each line, where `extra_l` is the line's cap of extra units, 1 by default (the solver buys an extra unit only when that lowers the total; extras beyond `q_l` are reported separately).
2. Stock and per-customer limits: `Σ_{l,m} x[l,o,m] ≤ u_o`.
3. Order switch: `x[l,o,m] ≤ BIG · y[g(o)]`.
4. One payment method per order: `Σ_m w[g,m] = y[g]` and `x[l,o,m] ≤ BIG · w[g(o),m]`.
5. Free shipping: `S[g] ≥ T_g · free[g]`, `free[g] ≤ y[g]`.
6. Coupon usable only on a placed order: `z[k] ≤ y[g(k)]`; minimum: `S_k ≥ min_k · z[k]` (or `S[g]` if the minimum is on the whole order).
7. Coupon value: percent `d[k] ≤ r_k · S_k`; fixed `d[k] ≤ v_k`; and `d[k] ≤ cap_k · z[k]` (cap = `v_k` for fixed coupons).
8. Stacking: `Σ_{k ∈ g, not stackable} z[k] ≤ 1` per order group.
9. Cashback: `cb[g] ≤ b_g · (S[g] − Σ_{k ∈ g} d[k])`, `cb[g] ≤ bcap_g · y[g]`.

10. Deadline: offers with `a_o > D` are left out of the valid pairs, and offers without an arrival date are never bought when there is a deadline. Only if buying on time is proven impossible, solve again with the late offers and minimize, in this order: the maximum lateness, the number of late units, the real total. That plan is returned with `deadline_met = false`.

**Objective:** minimize `Σ_g (S[g] + ship[g]) − Σ_k d[k] − Σ_g cb[g]`.

**Lines that cannot be bought:** a line that cannot be bought in full is listed as unfulfillable with its reason, and the rest of the list is planned.

**Ties:** between plans with the same real total, Cava takes the one with fewer units, then fewer orders, then the earlier last arrival.

`product.md` §5 describes the implemented model.

**Extensions kept out of v1 but compatible with the model:** (shipping quotes for the exact basket are in v1 since M2-12, handled by a re-solve loop: solve, quote the chosen baskets, update fees, solve again until stable), minimum seller trust (filter offers), splitting one store into two orders to use a per-order coupon twice (duplicate the group).

### What the plan looks like

```
Buy plan for "3 PCs, order #12"           Data from 20 Dec 14:00
────────────────────────────────────────────────────────────────
Order 1  Kabum      PIX   coupon TATU10 (verified)
         3× Ryzen 5 7600 ........ R$ 3,147.00
         3× SSD 1TB NVMe ........ R$ 1,199.70
         shipping ............... R$     0.00 (free over R$ 300)
         coupon ................. − R$  150.00
         order total ............ R$ 4,196.70
         cashback (later) ....... − R$  125.90
Order 2  Mercado Livre · seller XYZ  ...
...
────────────────────────────────────────────────────────────────
PAY NOW R$ 18,432.10 · CASHBACK R$ 410.00 · REAL TOTAL R$ 18,022.10
vs. cheapest single store (Kabum): R$ 19,980.00 → saving R$ 1,957.90 (9.8%)
```

Every plan also shows the saving versus simpler options: all from one store, and the cheapest offer per item (chosen by unit price alone, with shipping charged, without coupons or cashback).

---

## 9. Module 5: Monitor and alerts

- **Watchlists:** items and saved shopping lists Cava keeps an eye on.
- **Schedule:** collect prices **5 times a day** (08/11/14/17/20 h by default, configurable in `monitoring-settings.json`). The app runs in the Windows tray so the schedule keeps going with the window closed. On start, one catch-up run starts when a run time has passed since the last completed run began; a run that comes due while another is going is recorded as skipped. Implemented in M3-1 as `TickSchedule` over the `Scheduler` port (in-app adapter); the tray and the start at launch are in the desktop shell (#35).
- **Price history:** every price seen is stored with its time.
- **Re-optimize after each run:** a run collects, then identifies, then gives every saved list a new plan (`ReplanShoppingList`); it never deletes a past run, plan or price (BR-MON-5). Implemented in M3-5: for a list still to buy, the new plan becomes the next plan version (Current; older ones Superseded) only when it differs materially (1% or R$ 50.00 of the real total, an invalidated offer or coupon, a changed deadline or completeness); a purchase-mode plan first reads again the offers older than 2 h, and the alerts `plan_ready`, `plan_version`, `deadline_not_met` and `plan_incomplete` follow (`ReportPlanState`).
- **Alerts (MVP): in-app alert list + Windows notifications.** Triggers:
  - a saved list got at least 3% cheaper,
  - an item dropped below a target price or its 90-day low,
  - a new verified coupon applies to a saved list,
  - a connector becomes Failing or Blocked.
- **Alert providers are pluggable:** every channel implements one `AlertChannel` interface. WhatsApp, Telegram or e-mail can be added later without changing the rules that create alerts. Implemented in M3-2: the in-app list is the alert store itself, written first; `AlertChannel` serves the outbound channels (Windows now); one open alert per type and subject, and the connector Failing and Blocked triggers. Implemented in M3-3 (`watchlists` context): the list-cheaper (reference: the last alerted total, else the oldest complete plan), target, 90-day-low (14 days of history) and coupon triggers run after each completed or partially failed run, through a `CompositeRunListener` beside the connector listener; the screens come with #36.

---

## 10. Seller trust (future)

All sellers start with no history, so the MVP doesn't filter by trust. A trust field per seller and a minimum-trust filter can be added later, once there is enough history (marketplace reputation + our own purchases), without changing the solver model (§8).

---

## 10b. Requests from the store through the relay and Kafka

The store (TatuDaki, see `tatudaki-store-design.md` §6) batches paid PC orders and sends Cava **one purchase request per batch**. It also sends **quote requests** a few times a day to keep its prices current. Cava answers each one with a buy plan. The store still knows nothing about where things are bought; Cava still knows nothing about PCs.

A local relay connects the store and Kafka, and Cava only sees Kafka: the topology is in `tatudaki-store-design.md` §6.1 (D1).

### Topics Cava uses

| Topic | Cava | Content |
|---|---|---|
| `tatudaki.purchase-requests` | reads | request id, batch id, `revision` (a higher one replaces the previous), **deadline** (latest date all items must reach the workshop), lines: quantity, accepted product identifiers (EAN/MPN/brand+model, main + alternatives), `used_allowed`, and opaque `refs` (which store orders each line serves) |
| `tatudaki.quote-requests` | reads | the same kind of lines, in quote mode |
| `tatudaki.cava.buy-plans` | writes | request id, plan id and version, status, source orders (items, coupons, payment, shipping, cashback), pay now, real total, **expected arrival per item**, late items, unfulfillable lines, data as-of |
| `tatudaki.cava.quotes` | writes | the same content as a buy plan, for a quote request |
| `tatudaki.cava.purchases-recorded` | writes | plan id, which source orders a person actually placed, real amounts paid, tracking if any |

The message rules (Protobuf, money, ids, keys) are in `tatudaki-store-design.md` §6.2. As there, v1 has no destination CEP and no assembly-center field, and no customer CEP, address or personal data crosses. On Cava's side, the consumer is **idempotent** (a processed-message table; the same id twice does nothing), and Cava publishes through an **outbox** table written in the same transaction as the plan, so a crash never loses a plan.

### Purchase mode vs quote mode

| | Purchase | Quote |
|---|---|---|
| Who sends it | Store, when a batch of paid orders closes | Store's pricing job, a few times a day |
| Data used | Refreshes prices of the requested items first if older than ~2 h, then plans | Uses the latest collected prices; no extra scraping |
| Result | Buy plan shown in the panel as **to buy**, with an in-app/Windows alert | Answer only: nothing to buy, nothing shown as a task |
| Kept watching? | Yes, until a person marks it bought: when the change reaches 1% or R$ 50, or an offer is no longer valid, Cava re-plans and publishes a new **plan version** for the same request. A partial purchase freezes the plan | No |
| After buying | Person marks source orders as placed → `tatudaki.cava.purchases-recorded` | — |

Both go through the same `CreateBuyPlan` use case; mode only changes what happens before and after it.

### Deadline

Every shopping list can carry a **deadline** (latest arrival date at the workshop). Each offer has an **expected arrival date** = handling days from the source's estimate row + shipping days for the workshop CEP (from the site's shipping calculator when it states them, else from the estimate row), counted once from the next business day after the snapshot's São Paulo date. An arrival whose shipping days come from the estimate row is marked **estimated**, and it counts for a deadline and lateness exactly like any other arrival. In the optimizer this is a filter: offers that would arrive after the deadline aren't used while the list can be bought on time (§8 exact model, constraint 10).

If buying on time is proven impossible, Cava still answers, with `deadline_met = false`: the plan has the least maximum lateness, then the fewest late units, then the lowest real total, and it lists the late items. The answer also lists the unfulfillable lines, if any. The store decides what to do (alert the team, warn the customer). Cava never silently drops the deadline.

### Where it fits in the clean architecture

- **Inbound adapter:** `KafkaRequestConsumer` reads both request topics, maps messages to a domain `ShoppingList` (mode, deadline, refs) and calls `CreateBuyPlan`. The file import and the desktop screen are just other inbound adapters to the same use case.
- **Outbound port:** `PlanPublisher` (`publish_plan`, `publish_quote`, `publish_purchases_recorded`), with a Kafka adapter behind the outbox. A no-op adapter lets Cava run without Kafka.
- New use case **`RecordPurchase`** (person marks source orders placed → saved + published).
- Kafka runs in LocalPlatform (D1.b.4); Cava reaches it at `localhost:9092`.

---

## 11. Clean architecture

Dependencies point **inward only**. The core (what Cava *is*) knows nothing about Playwright, SQLite, Windows or the UI.

```
┌──────────────────────────────────────────────────────────────┐
│ FRAMEWORKS & UI  desktop UI · tray · scheduler               │
│ ┌──────────────────────────────────────────────────────────┐ │
│ │ ADAPTERS  Playwright connectors (kabum, pichau, ...)     │ │
│ │           SQLite repositories · solver (HiGHS)           │ │
│ │           Windows toast + in-app alert channels          │ │
│ │ ┌──────────────────────────────────────────────────────┐ │ │
│ │ │ APPLICATION (use cases + ports/interfaces)           │ │ │
│ │ │  CollectOffers · IdentifyProduct · CreateBuyPlan     │ │ │
│ │ │  MonitorWatchlists · RaiseAlert · ReviewMatch        │ │ │
│ │ │ ┌──────────────────────────────────────────────────┐ │ │ │
│ │ │ │ DOMAIN  Product · Offer · Seller · Coupon ·      │ │ │ │
│ │ │ │ Cashback · ShippingRule · ShoppingList · BuyPlan │ │ │ │
│ │ │ └──────────────────────────────────────────────────┘ │ │ │
│ │ └──────────────────────────────────────────────────────┘ │ │
│ └──────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────┘
```

**Ports (interfaces in the application layer), each with MVP adapters and future ones:**

| Port | MVP adapter | Future adapters |
|---|---|---|
| `SourceConnector` (search, read offer, read shipping) | Playwright scrapers per store | Official APIs, affiliate feeds, HTTP scrapers |
| `CouponProvider` | Pichau promotions page (M2-14), manual entry | Affiliate coupon feeds |
| `ProductMatcher` | Codes | None planned |
| `ProductTextMatcher` | Brand, model and title words | AI matcher |
| `PlanSolver` | HiGHS MILP | Any other solver |
| `PlanPublisher` (outbound) | Kafka producer via outbox; no-op when Kafka is off | Webhooks, REST |
| Inbound request adapters (call use cases) | Desktop screen, file import, Kafka consumer | REST API |
| `Repositories` (offers, products, coupons, lists, plans, alerts) | SQLite | PostgreSQL for a server version |
| `AlertChannel` | In-app list, Windows notification | WhatsApp, Telegram, e-mail |
| `Scheduler` / `Clock` | In-app scheduler | OS task scheduler, server cron |

**Project layout:**

```
cava/
  src/cava/
    core/
      shared_kernel/       Result, dispatch port, money, calendar, clock
      <context>/           collection, identification, discounts, planning, purchasing, monitoring, integration
        domain/            entities and pure rules (no imports from outside)
        application/       commands, queries, handlers, ports
        infrastructure/    adapters of the ports: connectors, solver, persistence, messaging...
    desktop/               desktop app (screens, tray)
    app/                   wiring (composition root), database and migrations
  tests/
    unit/                  domain and use cases, without browser or DB
    integration/           adapters
    acceptance/            Given/When/Then scenarios
```

`CreateBuyPlan` is a use case that calls the `PlanSolver` port. The HiGHS adapter builds the mathematical model in infrastructure, and the domain recomputes and checks the result, so the math is testable with fake offers and no scraping.

---

## 12. Desktop app screens

1. **Shopping list:** paste or type items + quantities, mark alternatives and "used allowed", set a deadline, or import a list from a file. Lists from the store arrive through the relay and Kafka and show here with their request id.
2. **Buy plan:** orders, coupons, payment, shipping, cashback, saving; mark orders as bought.
3. **Search item:** all current offers for one item, with history chart.
4. **Watchlists and alerts.**
5. **Review queue:** uncertain product matches.
6. **Sources:** last run and health per connector, run now, open the browser for a site.

Implementation status (#35): the Qt-free part of screens 1 and 2 exists in `cava.desktop` (pt-BR formatting and messages, the plan screen model, the shopping-list and plan view models over a `Dispatcher` port) and `cava.app.desktop_launch` builds the `DesktopRuntime` (`python -m cava.app`; data folder from `CAVA_HOME`, else `%LOCALAPPDATA%\Cava`, else `~/.local/share/cava`). The Qt shell is in `cava.desktop.qt` (window with two screens, widgets, record dialog, `QThreadPool` dispatcher, tray with "Abrir Cava" and "Sair", closing hides the window, scheduler started at launch and stopped once by "Sair"); it is the only package that imports PySide6. Screens 3 and 4 are #36. Screens 5 and 6 (review queue; sources with the coupon and cashback tabs) are #37 and exist in `cava.desktop` and `cava.desktop.qt`.

Cava never buys on its own. A person places each order.

---

## 13. Data model (simplified)

These tables are conceptual. The Alembic migrations in `cava/` are the real schema.

```
products         (id, name, brand, model, mpn)
product_gtins    (gtin, product_id)                               ← a product may have several EANs
match_decisions  (listing_id, outcome: linked/unmatched/conflict/doubtful/ignored, basis: EAN/MPN/TEXT/ANSWER, product_id, both products of a conflict, decided_at)
review_items     (id, listing_id, status: open/answered/withdrawn, opened_at, closed_at, gtin, mpn_key, answer: same/different/new/ignore, answer_product_id)  ← one open per listing
review_item_candidates (item_id, product_id, position, reason: EAN/MPN/TEXT/ANSWER, similarity)
sources          (id, name, type)                                  ← shipping rules, estimates and the workshop CEP live in the settings JSON file
sellers          (id, source_id, external_id)
listings         (id, source_id, seller_id, product_id, url, condition, max_per_customer)
price_snapshots  (listing_id, seen_at, price_card, price_pix, stock)
coupons          (id, source, seller, code, provenance: manual/scraped/account, discount_kind: percent/amount/free_shipping, percent, cap, amount, minimum_amount, minimum_base: eligible_items/whole_order, stackable, multi_use, expires_at, eligibility_known, cashback_provider, verification: unverified/verified/failed, verified_at, added_at)
coupon_eligible_products (coupon_id, product_id)
coupon_events    (id, coupon_id, kind: added/verified/failed, at, recorded_by, note)   -- append-only
cashback_rules   (id, source, provider, provider_key, kind, percent, cap, minimum, valid_until, void_with_outside_coupons, origin manual|portal, version, created_at, ended_at; one current version per source and provider)
cashback_providers (provider_key, provider, enabled, changed_at) + cashback_provider_changes (append-only log)
shopping_lists   (id, name, constraints, mode: purchase/quote, deadline, request_id, batch_id)
list_lines       (list_id, quantity, acceptable product_ids, used_allowed, refs, rejection)
plans            (id, list_id, version, created_at, pay_now, cashback, total, deadline_met, data_as_of, listings_awaiting_review, orders JSON with shipping basis per order and expected arrival and estimated mark per item)
purchase_lists   (shopping_list_id, status to_buy|dismissed, origin desktop, marked_at, marked_by, frozen_at, dismissed_at/by/reason)  ← purchasing_0001
purchases        (id, shopping_list_id, plan_id, order_number, source, seller, planned_total, planned_shipping, amount_paid, deviation_amount/percent, placed_at, recorded_at, recorded_by, coupon_codes, tracking, shipping_paid + deviation, arrived_on, arrival_business_days)  ← never deleted or changed, only the arrival is added
purchase_items   (purchase_id, item_number, offer_id, line_number, quantity)  ← snapshot of what the order bought
processed_msgs   (message_id, processed_at)                       ← idempotent consumer
outbox           (id, topic, key, payload, created_at, published_at)
watched_products (product_id, watched_since)                      ← every product a shopping list named by identifiers
watchlist_items  (product_id, target_price, added_at)                ← M3-3; saved lists are the purchase-mode shopping_lists
list_references  (shopping_list_id, reference_total, kind first_plan/alerted, set_at, source_plan_id)  ← M3-3
monitoring_runs  (id, trigger, status, skip_reason, due_at, started_at, finished_at, failure)  ← never deleted
monitoring_run_sources / monitoring_run_lists  (per-source and per-list results of a run)
alerts           (id, type, payload, created_at, seen)
```

---

## 14. MVP plan

| Step | What | Done when |
|---|---|---|
| 1 | **Project skeleton**: clean architecture layout, domain entities, ports, SQLite, tests | Use cases run with fake adapters |
| 2 | **Optimizer v1** (with fake data): quantities, stock limits, shipping, PIX, coupons, cashback, extra items | Unit tests prove the cheapest plan on hand-made cases |
| 3 | **Playwright connectors**: Kabum, Pichau, Terabyte, Mercado Livre | Offers for a test list of ~50 items collected reliably |
| 4 | **Identify**: codes + text match + review queue | Same product recognized across the 4 sources |
| 5 | **Shipping** via each site's calculator for the workshop CEP (M2-12; the calculator layouts are assumptions until observed) | Within ~10% of real checkout |
| 6 | **Coupons + cashback** v1: manual + one scraped source each | Plan applies them with their rules |
| 7 | **Monitor**: 5×/day schedule, tray, history, in-app + Windows alerts | Alert fires when a saved list gets cheaper |
| 8 | **Desktop UI** screens (§12) | Team pastes "parts for 3 PCs" and gets the plan |
| 9 | **Kafka adapters**: consume purchase/quote requests, publish plans, quotes and purchases recorded (outbox, idempotent). Planned in M7 | A request from the store produces a plan on `tatudaki.cava.buy-plans`; replaying it changes nothing |
| 10 | More sources (Amazon BR built in M9-1, Magazine Luiza in M9-2; OLX) | Added as new connectors only |

Step 2 comes before scraping on purpose: the optimizer is the core value, and it can be built and proven with fake offers.

**How we'll know it works:** for a real list (e.g. 3 PCs), Cava's plan is equal to or cheaper than a careful manual purchase, and the plan's total matches the real checkout within ~2%.

---

## 15. Stack

| Layer | Choice |
|---|---|
| Language | **Python** ✅ |
| Browser scraping | **Playwright** (Chromium) ✅ |
| Optimizer | HiGHS (`highspy`) |
| Storage | SQLite (local file), behind repositories |
| Desktop UI | **PySide6** (Qt, native Windows look; D6.a) |
| Notifications | Windows toast notifications through PowerShell (standard library only), behind `AlertChannel` |
| Messaging | Kafka client for Python (e.g. `confluent-kafka`) with Protobuf messages, behind `PlanPublisher` and an inbound adapter |
| Packaging | PyInstaller one-folder build, Inno Setup per-user installer (`Cava-Setup-<version>.exe`, unsigned, built in CI), Chromium downloaded to `%LOCALAPPDATA%\Cava\browsers` at first run |
| Deployment | Native Windows app outside the Compose project, no CLI (see `tatudaki-store-design.md` §9.1) |

---

## 16. Decisions log

| # | Question | Answer (Victor, 20 Dec) |
|---|---|---|
| 1 | Stack | Python ✅, desktop app, Playwright for now |
| 2 | Checks per day | 5 |
| 3 | Cashback | Counted in the total |
| 4 | Extra items for free shipping / coupon minimum | Yes, when items are related and can be grouped, or the discount really increases |
| 5 | Condition / trust / number of orders | New by default, used only where a line allows it; min seller trust later; unlimited orders |
| 6 | Alerts | In-app + Windows now, pluggable providers, clean architecture |
| 7 | Scope | Buy/purchase/order optimization belongs to Cava |
| – | Data collection | Scraping only for now, keep connectors |
| – | Store integration | Store sends purchase requests (batches of paid orders) and quote requests through the relay and Kafka; Cava answers with plans (from `tatudaki-store-design.md`) |
| – | Desktop UI | PySide6 (D6.a) |
| – | Destination CEP | A Cava setting (the workshop), unrelated to customers and never sent by the store (B1) |

---

## 17. Engineering handoff

What an engineering plan can rely on. Everything here follows the clean architecture in §11.

### 17.1 Port interfaces (Python sketch)

```python
class SourceConnector(Protocol):
    def search(self, query: ProductQuery) -> Result[tuple[ObservedListing, ...], ConnectorFailure]: ...
    def refresh(self, listing: Listing) -> Result[ObservedListing | ListingGone, ConnectorFailure]: ...
    def shipping_quote(self, basket: tuple[BasketItem, ...], cep: Cep) -> Result[ShippingQuote | None, ConnectorFailure]: ...

class SourceConnectors(Protocol):
    def sources(self) -> tuple[Source, ...]: ...
    def open(self, source_id: SourceId) -> AbstractContextManager[SourceConnector]: ...  # one run of one source

class CouponCatalog(Protocol):                                             # planning reads coupons through it
    def coupons_for(self, order_groups: frozenset[OrderGroup], at: datetime) -> tuple[Coupon, ...]: ...
    def coupon_price_bases_for(self, sources: frozenset[str]) -> tuple[CouponPriceBaseRule, ...]: ...

class CouponRepository(Protocol):                                          # Discounts; no delete
    def add(self, coupon: Coupon, event: CouponEvent) -> None: ...
    def get(self, coupon_id: CouponId) -> Coupon | None: ...
    def find_current(self, source: str, seller: str | None, code: CouponCode, at: datetime) -> Coupon | None: ...
    def save(self, coupon: Coupon, event: CouponEvent) -> None: ...
    def record_sighting(self, coupon_id: CouponId, at: datetime) -> None: ...
    def list_all(self) -> tuple[Coupon, ...]: ...
    def events_of(self, coupon_ids: Iterable[CouponId]) -> dict[CouponId, tuple[CouponEvent, ...]]: ...

class CouponProvider(Protocol):                                            # Discounts; primitives, no domain types
    def fetch(self) -> Result[CouponsRead, CouponProviderFailure]: ...

class CouponProviders(Protocol):
    def providers(self) -> tuple[CouponProviderInfo, ...]: ...
    def open(self, provider_id: str) -> AbstractContextManager[CouponProvider]: ...

class CashbackProviders(Protocol):
    def names(self) -> tuple[str, ...]: ...
    def open(self, name: str) -> AbstractContextManager[CashbackProvider]: ...  # one run of one portal

class CashbackProvider(Protocol):
    def fetch(self) -> Result[tuple[PortalRate, ...], CashbackFetchFailure]: ...  # every store the portal lists, one read

class ProductMatcher(Protocol):
    def match(self, identifiers: ProductIdentifiers) -> Linked | Conflict | Unmatched: ...  # by codes only

class ProductTextMatcher(Protocol):
    def with_known_products(self) -> ProductTextComparison: ...  # once per run; an AI matcher would sit here

class ProductTextComparison(Protocol):
    def match(self, listing: CollectedListing, rejected: Set[ProductId] = frozenset()) -> TextMatch: ...  # linked product, if any, and candidates

class PlanSolver(Protocol):
    def solve(self, problem: PlanProblem, time_limit: timedelta) -> Result[PlanSolution, SolverGaveUp]: ...

class AlertChannel(Protocol):
    channel_id: str
    def send(self, alert: Alert) -> None: ...

class PlanPublisher(Protocol):
    def publish_plan(self, plan: BuyPlan) -> None: ...                     # purchase mode, also new versions
    def publish_quote(self, plan: BuyPlan) -> None: ...
    def publish_purchases_recorded(self, record: PurchaseRecord) -> None: ...

# Repositories: ProductRepo, OfferRepo, CouponRepo, ShoppingListRepo, PlanRepo, AlertRepo, ProcessedMessageRepo, OutboxRepo
```

Domain objects are plain dataclasses with no imports from adapters. Money is always `Decimal` in BRL, never float.

### 17.2 Use cases

| Use case | In | Out |
|---|---|---|
| `CollectOffers` | sources, product/watchlist | new price snapshots (suspect ones marked), health status |
| `ListSourcesHealth` | nothing | per source: health, reason, since when, last run and last healthy run, whether its offers are stale |
| `IdentifyProduct` | listing ids (none: every open listing) | per listing: linked product and basis, unmatched, conflict with both products, doubtful, or ignored; review items opened, updated or withdrawn |
| `ResolveProducts` | per line, its items (EAN, MPN, brand, model) | per line: products, those created, ignored codes, or the rejection; every accepted product is watched |
| `ReadShoppingList` | pasted text or file bytes | the lines, or every problem with its row number; creates nothing |
| `FindProducts` | per line, its items (EAN, MPN, brand, model) | per line: the known products, or the rejection; creates and watches nothing (M2-16) |
| `CoverageReport` | pasted text or file bytes | per line: products, sources with a linked fresh offer, listings awaiting review; the list's review backlog and a summary such as `42/50 found on 4 sources`; reads only (M2-16) |
| `CreateBuyPlan` | shopping list (lines by product id or by identifiers, mode, deadline, refs), options | what the identifiers of each line turned out to be, and `BuyPlan` (orders, coupons, payment, shipping, cashback, extras, expected arrivals, deadline met, unfulfillable lines, saving, listings awaiting review), from collected offers or the JSON fixture; published if it came from Kafka |
| `AddCoupon` | source, optional seller, code, discount, minimum with base, eligible products, expiry date, who | the coupon id; stored unverified with its first history event; refused when the same code is current |
| `VerifyCoupon` | coupon id, who | verified for 7 days; refused for an expired coupon |
| `MarkCouponFailed` | coupon id, who, optional note | coupon failed until verified again; event kept |
| `ListCoupons` | optional source, usable only | every coupon with terms, provenance, verification as of now, `verified_until`, expiry and history |
| `AddCashbackRule` | source, provider, kind, percent, optional cap, minimum, last valid day, void flag | rule added, changed (new version) or unchanged; refused when invalid, unknown source or provider kind conflict |
| `SetCashbackEnabled` | provider, on or off | the switch (rules and versions stay); one logged change per real change |
| `RefreshCashbackRules` | portal name | counts: added, changed, unchanged, ended, skipped (manual wins), ignored stores, unreadable entries; or the failure, with nothing changed |
| `ListCashbackRules` | include history | rules with origin, version, validity and whether their provider is on |
| `MonitorWatchlists` (M3-1: `TickSchedule`, `RunMonitoringNow`, `ExecuteMonitoringRun`, `ListMonitoringRuns`) | schedule tick, or a manual run | one run: a result per source and per saved list, status `Completed`, `Partially failed`, `Failed` or `Skipped`; connector alerts follow each run (M3-2) |
| `RaiseAlert` | alert rule result | alert stored + sent to every enabled channel |
| `ReportPlanState` (M3-5) | list, Current plan version, deadline met, complete, event (`ready`, `new_version`, `checked`) | raises `plan_ready` or `plan_version` and syncs `deadline_not_met` and `plan_incomplete` through `RaiseAlert` and `ClearAlert`; a failure never fails the caller |
| `ReviewMatch` (`ListReviewItems`, `AnswerReviewItem`) | review item, and the person's same/different/new/ignore | open items with their candidates; answer saved, applied at once and reused until the codes change |
| `MarkListToBuy` (M3-4) | shopping list id, who | the saved list becomes a purchase list ("para comprar", origin desktop, never published); idempotent; refused for a quote list, a list without a plan or a dismissed one |
| `RecordPurchase` (M3-4) | plan id, order number, amount paid, who, optional placed time, tracking, shipping paid, coupon codes | one source order of the latest plan saved with its stored deviation and the list frozen (plan stops being re-planned as a whole); coupons used become verified; per-CPF limit warnings; publishing `tatudaki.cava.purchases-recorded` comes with M7 (#81) |
| `ReplanRemaining` (M3-4) | shopping list id, optional include stale | a new plan version that keeps every recorded order as planned and plans only what remains; refused when nothing is recorded or nothing remains |
| `DismissPurchaseList` (M3-4) | shopping list id, reason, who | the list is dismissed for good; its purchases and deviations stay |
| `RecordArrival` (M3-4) | purchase id, arrival date, who | business days from placed to arrival, which with the shipping paid correct the shipping estimate table |
| `VerifyCouponUsed` (M3-4, Discounts) | source, seller, code, placed instant, who | the coupon is verified as of the purchase unless a later verification or failure exists; outcome per code |
| `ListPurchaseLists`, `GetPurchaseStatus` (M3-4) | optional include dismissed; shopping list id | lists with plan version, recorded orders and deviation; per-order status with planned and paid totals, shipping, deviation, warnings and the accuracy against the 2% and 10% targets |

### 17.3 Quality targets

| Topic | Target |
|---|---|
| Plan speed | ≤ 5 s for 50 lines × 500 offers (solver time limit, best plan returned if hit) |
| Request handling | quote answered within 1 min; purchase plan within 30 min (includes refreshing stale prices) |
| Messaging | at-least-once delivery, idempotent consumer, outbox publishing; Cava works with Kafka switched off |
| Plan accuracy | plan total within 2% of real checkout |
| Freshness | each watched item collected 5×/day; offers older than 24 h marked stale and excluded by default |
| Scraping | ≥ 3 s between pages per site; a failing site never stops the others |
| Robustness | connector failures are logged and alerted, never crash the app |
| Data | all prices kept with timestamps (history is never deleted) |
| Platform | Windows 10/11, single user, local SQLite file, runs in tray |

### 17.4 Testing strategy

- **Domain and optimizer:** unit tests with hand-made offers where the cheapest plan is known (free-shipping threshold, coupon minimum, cap, stacking, cashback, used vs new, stock limit, extra unit that pays off, extra unit that doesn't).
- **Use cases:** tests with fake connectors, in-memory repositories and a fake alert channel.
- **Connectors:** tests against saved HTML snapshots of each site (no network), plus an opt-in "live smoke test" in pytest (Q15).
- **End to end:** one real shopping list run by hand each week, compared with a manual purchase.

### 17.5 Out of scope for the MVP

- Buying automatically (a person always places the orders).
- Product knowledge (compatibility, builds): belongs to the store app.
- Official APIs and affiliate feeds, server/web version, multiple users.
- Alert channels other than in-app and Windows notifications.
- Seller trust filtering (can be added later, see §10).

### 17.6 Main risks

| Risk | Mitigation |
|---|---|
| Sites change layout or block scraping | one connector per site, HTML snapshot tests, health alerts, slow polite pace, persistent browser profile |
| Shipping quotes need the exact basket | re-solve loop (§8 extensions), estimate table as fallback |
| Coupons are often fake or expired | verified/unverified flag, two totals in the plan |
| Same product not recognized across sites | EAN/MPN first, review queue, remembered decisions |
| Cashback paid late or not at all | shown on its own line; can be switched off per provider |
