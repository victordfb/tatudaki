# TatuDaki Store: Business Design (MVP)

> The store side of TatuDaki. It decides **what** to sell and **what** to buy. Cava decides **where and how** to buy it for the least money.

Status: first draft (20 Dec 2026), from Victor's brief of 20 Dec. Open choices are marked **[DECIDE]**. No code is written yet.

Related docs: `business-model.md` (the whole business), `cava-architecture-and-mvp.md` (the buying engine).

---

## 1. The MVP in one paragraph

The store sells **PCs as products**, such as *PC Game Master*. Each product is a tier with a defined level of performance and a **configuration**: a list of components with their specs (CPU, memory, GPU...). Every PC is **built on demand**: there is no PC stock in the MVP, because the goal is to validate the idea with little money at risk. When a customer pays, the order goes to a **Kafka queue**; the store groups paid orders into **batches** and asks Cava for the cheapest way to buy all their parts together. Because parts are bought after the sale, the customer is **told the delivery deadline clearly** before and after paying. If the MVP proves it makes money, best-selling products move to **in-stock** ("pronta entrega").

---

## 2. Who owns what

| Topic | Owner |
|---|---|
| Products, tiers, configurations, component specs | **TatuDaki** |
| Compatibility between components | **TatuDaki** |
| Sale price, margin, delivery promise | **TatuDaki** |
| Orders, payment, customer communication | **TatuDaki** |
| When to send a purchase request (batching) | **TatuDaki** |
| Which store/seller, coupon, payment, shipping for each part | **Cava** |
| Price monitoring, coupons, cashback | **Cava** |
| Placing the purchases | A person (with Cava's plan) |
| Assembly, burn-in test, shipping to customer | Workshop (a person, tracked in TatuDaki) |

Cava never learns what a CPU is. TatuDaki never decides where to buy.

---

## 3. Products, tiers and configurations

### 3.1 The concepts

```
Product line        Product (tier)          Configuration (versioned)          Component
─────────────       ──────────────          ─────────────────────────          ─────────
TatuDaki Gamer ──►  PC Game Master  ──►  v3 (current, on sale)   ──►  CPU: Ryzen 7 7700 (+ alternatives)
                                       v2 (retired, 14 sold)           GPU: RTX 5070 12GB (+ alternatives)
                                       v1 (retired, 9 sold)            RAM: 2×16GB DDR5-6000 ...
```

- **Product line:** Gamer or Pro (see `business-model.md` §2).
- **Product (tier):** what the customer buys and sees on the site, e.g. *PC Game Start*, *PC Game Plus*, *PC Game Master*, *PC Game Ultra*. A product has a **performance promise** that stays the same even when parts change.
- **Configuration:** the exact list of components for a product at one point in time. It is **versioned**: when a part is swapped (new GPU generation, a cheaper equivalent), a new version is published and the old one is retired, never edited or deleted.
- **Component:** a catalog part with typed specs. Each slot in a configuration has one **main** component and optional **accepted alternatives** that give the same performance (these become the "alternatives" Cava can choose between).

### 3.2 Example tier ladder (Gamer line)

Names and targets are examples to tune with real prices. **[DECIDE]** final names (these, or the armadillo names from `business-model.md`, e.g. "Tatu Bolinha", or both: "PC Game Master · Tatu Canastra").

| Product | Performance promise | Typical parts (example) | Indicative price |
|---|---|---|---|
| PC Game Start | 1080p, high settings, 60+ fps in popular games | 6-core CPU, 16 GB, RTX 5060 class, 500 GB NVMe | R$ 4,000 to 5,500 |
| PC Game Plus | 1080p ultra / 1440p high, 100+ fps in eSports | 6-core newer CPU, 32 GB, RTX 5060 Ti class, 1 TB | R$ 6,000 to 7,500 |
| PC Game Master | 1440p ultra, 100+ fps; streaming | 8-core CPU, 32 GB DDR5, RTX 5070 class, 1 TB, 750 W Gold | R$ 8,500 to 11,000 |
| PC Game Ultra | 4K high / 1440p high refresh | 8-core X3D CPU, 32 GB, RTX 5080 class, 2 TB, 850 W Gold | R$ 14,000 to 20,000 |

The Pro line follows the same model with promises like "4K video editing timeline", "3D rendering", "local AI with 16 GB+ VRAM".

### 3.3 Component specs (what we store)

Specs are typed per component type, because compatibility rules need them. Minimum set:

| Type | Specs stored |
|---|---|
| CPU | brand, model, socket, cores/threads, base/boost clock, TDP, integrated GPU (y/n), supported memory type |
| Motherboard | socket, chipset, form factor, memory type, memory slots, max memory, M.2 slots (and PCIe gen), PCIe x16 slots |
| Memory | type (DDR4/DDR5), capacity per module, modules, speed (MT/s), latency |
| GPU | chipset, VRAM, length (mm), slots, recommended PSU (W), power connectors |
| Storage | interface (NVMe/SATA), PCIe gen, capacity, form factor (M.2 2280, 2.5") |
| PSU | wattage, efficiency (80 Plus), modular, form factor, connectors (incl. 12V-2x6) |
| Case | supported motherboard form factors, max GPU length, max cooler height, radiator support, fans included |
| Cooler | type (air/AIO), supported sockets, height or radiator size, TDP rating |
| Extras | Wi-Fi card, OS license, fans: free-form specs |

Every component also keeps the **identifiers Cava needs** (EAN/GTIN, manufacturer part number, brand + model), so a configuration can be turned into a Cava shopping list without guessing.

### 3.4 Compatibility (store's job)

A configuration can only be **published** if it passes every rule. Rules are code in the domain layer, one class per rule, so they are easy to test and add:

- CPU socket = motherboard socket; cooler supports that socket.
- Memory type = motherboard memory type; modules ≤ slots; total ≤ max memory.
- Motherboard form factor fits the case.
- GPU length ≤ case max GPU length; cooler height ≤ case max cooler height (or radiator fits).
- PSU wattage ≥ (CPU TDP + GPU board power + 100 W base) × 1.3 headroom, and ≥ GPU's recommended PSU; PSU has the GPU's power connectors.
- NVMe drives ≤ M.2 slots.
- No integrated GPU and no dedicated GPU → invalid.

Rules run on the main component **and on every accepted alternative** against the rest of the configuration, so whatever Cava picks still fits.

### 3.5 "Keep the latest configurations sold"

Read as two things (Victor: correct me if you meant only one):

1. **History that never changes.** Each order stores a **snapshot** of the exact configuration version it bought (with specs). If the product changes tomorrow, the order, the invoice, the warranty and support still know what this customer has.
2. **Shown on the site.** A product page shows its **current configuration** and a section "Últimas configurações vendidas" listing the recent versions sold (date, main parts, how many sold). It builds trust and shows the store keeps parts up to date. **[DECIDE]** whether the count of units sold is shown publicly.

---

## 4. Pricing

On-demand means the store sells **before** it buys, so the sale price must survive price moves between the sale and the purchase.

```
sale price = estimated parts cost (from Cava)
           + assembly & test fee
           + packaging and shipping allowance (or charged apart by CEP)
           + payment fees (card installments cost more than PIX)
           + price-move buffer (e.g. 3 to 5% of parts cost)
           + target margin
```

- **Estimated parts cost** comes from Cava: the store asks Cava to plan "1 unit of configuration v3" (a *quote request*, see §6) a few times a day and keeps the latest total. Single-unit quotes are slightly pessimistic, because real batches often get better deals; that gap is extra margin.
- **Repricing:** when the estimated cost moves more than X% (e.g. 3%), the site price is updated (by a person approving in the MVP, automatic later).
- **Price lock:** the price the customer paid is final. If the real buy plan for an order costs more than *parts cost + buffer*, an alert goes to the team (and the product is repriced) but the customer is never charged more.
- **PIX vs card:** show both prices, as Brazilian stores do (e.g. "R$ 9.499 no PIX ou 10× de R$ 1.049").

**[DECIDE]** target margin per tier, buffer %, and repricing threshold.

---

## 5. On-demand orders and the delivery deadline

### 5.1 Delivery estimate

```
delivery days = batch wait          (0 to 2 business days, §6.3)
              + parts arrival       (slowest part in the plan; before a plan exists, use Cava's typical 3 to 7 business days)
              + assembly and burn-in (2 business days)
              + shipping to the customer (by CEP: carrier quote, 1 to 10 business days)
```

The store shows a **range** ("entrega em 10 a 15 dias úteis"), with the upper end as the **promise**. Example for São Paulo capital: 2 + 7 + 2 + 2 = up to 13 business days.

### 5.2 Where the customer is warned

| Moment | Message |
|---|---|
| Product card and page | Badge "Sob encomenda" and "Entrega estimada: 10 a 15 dias úteis para seu CEP" |
| Cart and checkout | Same range, plus a checkbox the customer must tick: "Entendo que este PC é montado sob encomenda e será entregue em até 15 dias úteis" |
| Confirmation e-mail / WhatsApp | Promised date (a real calendar date), order steps |
| Each status change | Parts bought, parts arrived, assembling, testing, shipped (with tracking) |
| Risk of delay | Proactive message **before** the promise is missed, with a new date and an option to cancel with full refund |

### 5.3 Legal notes (Brazil)

- The **delivery deadline must be stated before purchase** (Código de Defesa do Consumidor, and the e-commerce decree 7.962/2013 requires clear information on the offer and delivery).
- Online purchases have a **7-day right of withdrawal** after delivery (CDC art. 49). Our PCs are standard products, not one-off custom builds, so we assume it applies and price that risk in.
- **[DECIDE]** confirm both with an accountant/lawyer before launch.

### 5.4 Order lifecycle

```
CREATED ─► PAID ─► QUEUED_FOR_PURCHASE ─► PURCHASE_PLANNED ─► PARTS_ORDERED ─► PARTS_RECEIVED
                       │ (cancel = full refund)                                       │
                       ▼                                                              ▼
                   CANCELLED                       DELIVERED ◄─ SHIPPED ◄─ TESTED ◄─ ASSEMBLING
```

- Only **PAID** orders go to Cava (PIX confirmed or card approved). Unpaid orders never trigger a purchase.
- A customer can cancel for free until **PARTS_ORDERED**; after that, the right of withdrawal still applies but parts are already bought (they go to the next order of the same product, which on-demand makes easy).
- Every order keeps its **promised date**; a daily job flags orders at risk (expected date > promise).

---

## 6. Purchase requests to Cava over Kafka

### 6.1 Flow

```
 TatuDaki (store)                                Kafka                                Cava
 ────────────────                                ─────                                ────
 Order PAID ──(outbox)──► tatudaki.orders.paid ──► Purchase Batcher (in TatuDaki)
                                                    groups paid orders, watches deadlines
                                                          │ batch closed
                                                          ▼
                                       cava.purchase-requests ─────────────────────► consume, run CreateBuyPlan
                                                                                            │
 apply plan to orders: cost, part ETAs ◄──────────────── cava.buy-plans ◄──────────────────┘
 (alert if cost > price allows)                                                             │
                                                                                 person buys, marks orders bought
 orders → PARTS_ORDERED ◄─────────────────────────── cava.purchases-recorded ◄─────────────┘

 Pricing job ─────────────────────────────► cava.quote-requests ──► plan 1 unit, no purchase ──► cava.quotes ──► update estimated cost
```

### 6.2 Topics and messages

| Topic | Producer → Consumer | Content |
|---|---|---|
| `tatudaki.orders.paid` | store → batcher | order id, product, configuration version, quantity, CEP, promised date |
| `cava.purchase-requests` | store → Cava | request id, batch id, delivery CEP (the workshop), **deadline** (latest date parts must arrive), lines: quantity, accepted product identifiers (main + alternatives), `used_allowed` (false in MVP), and which orders each line serves |
| `cava.buy-plans` | Cava → store | request id, plan id, orders per source with items, coupons, payment, shipping, cashback, pay-now total, real total, expected arrival per item, data timestamp |
| `cava.purchases-recorded` | Cava → store | plan id, which source orders were actually placed, real amounts, tracking if any |
| `cava.quote-requests` / `cava.quotes` | store ↔ Cava | same shape as a purchase request with `mode = quote`; Cava answers but nothing is bought |

Rules for all messages:
- JSON with a `schema_version`; money as decimal strings in BRL, never floats (same rule as Cava).
- **Idempotent consumers:** every message has a unique id; reprocessing the same id does nothing.
- The store writes events to an **outbox table** in the same database transaction as the order change, and a relay publishes them to Kafka. No lost or phantom purchase requests if the app crashes.
- Key = batch id (purchase topics) or order id (order topics), so related messages stay in order.

### 6.3 Batching for better deals

Buying parts for several PCs at once helps Cava reach free-shipping thresholds and coupon minimums and use one order per store. Batching trades a little time for money, so it is bounded by the deadline:

A batch **closes** when the first of these happens:
1. **Size:** it reaches N PCs (e.g. 3), or
2. **Time:** the oldest order has waited T hours (e.g. 48 h, counted in business days), or
3. **Deadline guard:** waiting longer would put any order's promised date at risk (promise − assembly − shipping − typical parts arrival − safety margin ≤ now), or
4. **Manual:** a person closes it from the admin screen.

Then the store merges the lines of all orders (3 PCs needing the same SSD = one line with quantity 3), keeps the mapping "line → orders" and sends **one** purchase request. When the plan comes back, parts are allocated back to orders (parts are interchangeable, so any unit fits any order of that configuration).

The batch window (0 to 2 business days) is already inside the delivery promise of §5.1, so batching never adds days the customer wasn't told about.

**[DECIDE]** N and T. Starting suggestion: N = 3, T = 48 h; measure saving per batch size and tune.

### 6.4 What this means for Cava

Cava today is a desktop app that imports shopping lists from a file. To receive these messages it needs one new **inbound adapter** (a Kafka consumer that calls `CreateBuyPlan`) and an outbound one that publishes plans. Its clean architecture already allows this without changing the core. Two small additions to Cava's model: the **deadline** on a shopping list (its §8 already lists "delivery deadlines (filter offers)" as an extension) and the **quote mode**. This doc does not change the Cava doc; it's a follow-up for the Cava thread.

**[DECIDE]** where Kafka runs in the MVP. Suggestion: a single-node broker (Kafka in KRaft mode or Redpanda, which speaks the Kafka protocol) in Docker on the same machine as Cava, or a small managed Kafka once the store is online. Kafka is more than an MVP strictly needs, but it keeps the store and Cava fully decoupled and is the path Victor chose.

---

## 7. Path to in-stock PCs

Designed now so it's a new option later, not a rewrite.

- Every product has a **fulfillment mode**: `ON_DEMAND` (MVP, all products) or `IN_STOCK`.
- Ordering goes through a `FulfillmentStrategy` port: on-demand sends the order to the batcher; in-stock reserves a built unit and ships in 1 to 2 days. Delivery estimate and site badge ("Pronta entrega") come from the strategy.
- In stock means **built PCs** (or parts kits) recorded in an inventory module, each tied to a configuration version.
- A **stock purchase** is just another Cava purchase request with no customer orders behind it; Cava's "opportunistic buy" alerts (part well below its normal price) can feed it.

**When to switch a product to in-stock** (suggested gates, **[DECIDE]**):
- the product sells at least ~8 units/month for 3 months in a row,
- realized gross margin ≥ target after real buy costs,
- on-demand delivery is shown to cost conversions (e.g. many abandoned checkouts at the deadline step),
- there's cash to hold 1 to 2 weeks of sales in stock.

---

## 8. What the MVP must prove (metrics)

| Metric | Why |
|---|---|
| Orders per month, per product | Demand exists |
| **Realized gross margin per PC** = sale price − real parts cost (Cava's executed plan − cashback) − shipping − payment fees − assembly | The model makes money |
| Quote vs real cost gap | Pricing buffer is right |
| Batch saving vs single-PC buy | Batching is worth the wait |
| % delivered by the promised date | The deadline promise is safe |
| Checkout drop-off at the "sob encomenda" step | Whether in-stock is needed |
| Cancellations and withdrawals | Hidden cost of on-demand |

---

## 9. Architecture (Kotlin, clean architecture)

The store is a **Kotlin** app (Victor, 20 Dec). Same layering as Cava: dependencies point inward, the domain knows nothing about Kafka, the database or the web.

```
┌───────────────────────────────────────────────────────────────────────┐
│ FRAMEWORKS  web (site + admin) · Kafka client · DB · scheduler          │
│ ┌───────────────────────────────────────────────────────────────────┐ │
│ │ ADAPTERS  REST/web controllers · Kafka publisher/consumers · outbox │ │
│ │           Postgres repositories · payment gateway · carrier quotes   │ │
│ │           e-mail/WhatsApp notifier                                   │ │
│ │ ┌───────────────────────────────────────────────────────────────┐ │ │
│ │ │ APPLICATION  use cases + ports                                 │ │ │
│ │ │  PublishConfiguration · PriceProduct · EstimateDelivery         │ │ │
│ │ │  PlaceOrder · ConfirmPayment · CloseBatch · ApplyBuyPlan        │ │ │
│ │ │  RecordPurchases · AdvanceOrder · FlagOrdersAtRisk · Cancel     │ │ │
│ │ │ ┌───────────────────────────────────────────────────────────┐ │ │ │
│ │ │ │ DOMAIN  ProductLine · Product · Configuration · Component  │ │ │ │
│ │ │ │ Spec types · CompatibilityRule · Price · Order ·           │ │ │ │
│ │ │ │ DeliveryPromise · PurchaseBatch · FulfillmentMode          │ │ │ │
│ │ │ └───────────────────────────────────────────────────────────┘ │ │ │
│ │ └───────────────────────────────────────────────────────────────┘ │ │
│ └───────────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────────┘
```

**Ports**

| Port | MVP adapter | Later |
|---|---|---|
| `PurchaseRequestPublisher` / `BuyPlanListener` | Kafka (via outbox) | same |
| `CostEstimateSource` (quotes) | Kafka quote topics to Cava | same |
| `PaymentGateway` | **[DECIDE]** Mercado Pago or Pagar.me (PIX + card) | more |
| `ShippingQuoter` | **[DECIDE]** Melhor Envio (multi-carrier) or fixed table by region | carrier APIs |
| `CustomerNotifier` | e-mail | WhatsApp |
| `FulfillmentStrategy` | on-demand | in-stock |
| Repositories | PostgreSQL | same |

Money is `BigDecimal` in BRL everywhere. Domain and use cases are tested without Kafka or a database (fakes), compatibility rules have a test per rule, and Kafka contracts have tests shared with Cava (sample JSON files both sides validate).

**[DECIDE]** framework: Spring Boot (Kotlin) is the most common choice with mature Kafka and payment integrations; Ktor is lighter. And the storefront: server-rendered pages from the same app (fastest for the MVP) or a separate front-end later.

**Suggested layout**

```
tatudaki-store/
  domain/         catalog/ (products, configurations, components, specs, compatibility)
                  ordering/ (orders, delivery promise, batches)
  application/    ports/, usecases/
  adapters/       web/, kafka/, persistence/, payment/, shipping/, notify/
  app/            wiring, configuration
```

---

## 10. MVP scope and steps

| Step | What | Done when |
|---|---|---|
| 1 | Catalog: components with specs, products, versioned configurations, compatibility rules | Game Start/Plus/Master/Ultra published, each passing all rules |
| 2 | Kafka contracts with Cava (JSON samples) + quote flow | Store shows a cost estimate per configuration from Cava |
| 3 | Pricing and delivery estimate | Product page shows PIX/card price and "entrega em X a Y dias úteis" for a CEP |
| 4 | Checkout with deadline acceptance + payment (PIX first) | A real test order gets PAID |
| 5 | Batcher + purchase request + buy plan applied to orders | 3 test orders become one Cava plan, cost per order recorded |
| 6 | Order tracking, status messages, at-risk alerts, admin screen | A person moves an order to DELIVERED and the customer was informed at each step |
| 7 | "Últimas configurações vendidas" on product pages + MVP metrics report | Margin and on-time % visible per product |

Out of scope for the MVP: in-stock PCs, configurator (customer swaps parts), "monte pra mim", B2B quotes, used parts in customer machines, Mercado Livre storefront.

---

## 11. Open decisions

- **[DECIDE]** Product names (Game Start/Plus/Master/Ultra, armadillo names, or both).
- **[DECIDE]** Target margin per tier, price-move buffer %, repricing threshold.
- **[DECIDE]** Batch size N and max wait T (suggested 3 PCs / 48 h).
- **[DECIDE]** Where Kafka runs for the MVP.
- **[DECIDE]** Kotlin framework (Spring Boot or Ktor), payment gateway, shipping quotes provider.
- **[DECIDE]** Show the number of units sold publicly?
- **[DECIDE]** Legal check of delivery-deadline text and right of withdrawal.
- **[TODO for the Cava thread]** Kafka inbound/outbound adapters, deadline on shopping lists, quote mode.
