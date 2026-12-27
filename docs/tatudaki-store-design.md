# TatuDaki Store: Business Design (MVP)

> The store side of TatuDaki. It decides **what** to sell and **what** to buy. Cava decides **where and how** to buy it for the least money.

Status: aligned with the approved decisions by M1-13 (27 Dec 2026). Where this file differs from [product.md](product.md), `product.md` wins. Open choices are marked **[DECIDE]**. Letters and numbers such as B1 or D1 are the decisions in `product.md` §8.

Related docs: `product.md` (language, architecture, rules, decisions), `business-model.md` (the whole business), `cava-architecture-and-mvp.md` (the buying engine).

---

## 1. The MVP in one paragraph

The store sells **PCs as products**, such as *PC Game Master*. Each product is a tier with a defined level of performance and a **configuration**: a list of components with their specs (CPU, memory, GPU...). Every PC is **built on demand**: there is no PC stock in the MVP, because the goal is to validate the idea with little money at risk. When a customer pays, the order joins a **batch** in the store, and the store asks Cava for the cheapest way to buy all the parts of the batch together. Because parts are bought after the sale, the customer is **told the delivery deadline clearly** before and after paying. The site is nationwide, and the MVP delivers inside a **service area** around the workshop (§5.5). If the MVP proves it makes money, best-selling products move to **in-stock** ("pronta entrega").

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
| Assembly, burn-in test, delivery to the customer | Workshop (a person, tracked in TatuDaki) |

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

Rules run on **every combination** of main components and accepted alternatives, so whatever Cava picks still fits.

### 3.5 "Keep the latest configurations sold"

Read as two things (Victor: correct me if you meant only one):

1. **History that never changes.** Each order stores a **snapshot** of the exact configuration version it bought (with specs). If the product changes tomorrow, the order, the invoice, the warranty and support still know what this customer has.
2. **Shown on the site.** A product page shows its **current configuration** and a section "Últimas configurações vendidas" listing the recent versions sold (date, main parts). It builds trust and shows the store keeps parts up to date. The number of units sold is hidden at launch (C).

---

## 4. Pricing

On-demand means the store sells **before** it buys, so the sale price must survive price moves between the sale and the purchase.

```
sale price = estimated parts cost (Cava's pay-now total)
           + assembly & test fee
           + packaging
           + payment fees (PIX)
           + price-move buffer (e.g. 3 to 5% of parts cost)
           + target margin
```

The **delivery fee** is charged apart, by distance band (§5.5).

- **Estimated parts cost** comes from Cava: the store asks Cava to plan "1 unit of configuration v3" (a *quote request*, see §6) a few times a day and keeps the latest **pay-now total**, before cashback (B3). Cashback never lowers the price; it only appears in the realized margin, as "cashback previsto" (§8). Single-unit quotes are slightly pessimistic, because real batches often get better deals; that gap is extra margin.
- **Repricing:** quote → cost estimate → repricing proposal → approval by a person, all owned by Pricing (B9). A proposal is made when the estimated cost moves more than X% (e.g. 3%). Estimates older than 24 h are flagged; older than 72 h they pause the product.
- **Price lock:** the price the customer paid is final. If the real buy plan for an order costs more than *parts cost + buffer*, an alert goes to the team (and a repricing is proposed) but the customer is never charged more.
- **PIX only:** the PIX price is the only price shown and accepted (B4).

**[DECIDE]** the values of the target margin per tier, the buffer % and the repricing threshold. They are configuration values.

---

## 5. On-demand orders and the delivery deadline

### 5.1 Delivery estimate

```
delivery days = batch wait          (0 to 2 business days, §6.3)
              + parts arrival       (slowest part in the plan; before a plan exists, use Cava's typical 3 to 7 business days)
              + assembly and burn-in (2 business days)
              + delivery to the customer (days of the distance band, §5.5)
```

Business days count from the **next business day**, with an 18:00 cut-off and the national-holiday calendar shared with Cava (B2).

The store shows a **range** ("entrega em 10 a 15 dias úteis"), with the upper end as the **promise**. Example for São Paulo capital, with illustrative numbers: 2 + 7 + 2 + 2 = up to 13 business days.

### 5.2 Where the customer is warned

| Moment | Message |
|---|---|
| Product card and page | Badge "Sob encomenda" and, once a CEP is known, "Entrega estimada: 10 a 15 dias úteis para seu CEP" |
| CEP outside the service area | The customer is told that the store does not deliver there yet; an order cannot be created for it (§5.5) |
| Cart and checkout | Same range, plus a checkbox the customer must tick: "Entendo que este PC é montado sob encomenda e será entregue em até 15 dias úteis". The customer also accepts the conditional nature of the order: until the parts are bought, either side can cancel it with a full refund (D5) |
| Confirmation e-mail | Promised date (a real calendar date), order steps |
| Each status change (e-mail) | Parts bought, parts arrived, assembling, testing, "Saiu para entrega" or "Disponível para retirada" (§5.4), delivered. No tracking in the MVP |
| Risk of delay (e-mail) | Proactive message **before** the promise is missed, with a new date and an option to cancel with full refund |

Messages go by e-mail in the MVP; WhatsApp comes later.

### 5.3 Legal notes (Brazil)

- The **delivery deadline must be stated before purchase** (Código de Defesa do Consumidor, and the e-commerce decree 7.962/2013 requires clear information on the offer and delivery).
- Online purchases have a **7-day right of withdrawal** after delivery (CDC art. 49). Our PCs are standard products, not one-off custom builds, so we assume it applies and price that risk in.
- Both points, the refund rules and the cancellation window (§5.4) are confirmed in the legal review, issue M8-15. It blocks the local launch, not development (Q21).

### 5.4 Order lifecycle

```
CREATED ─► PAID ─► QUEUED_FOR_PURCHASE ─► PURCHASE_PLANNED ─► PARTS_ORDERED ─► PARTS_RECEIVED
                                                                                      │
                                                                                      ▼
                                       DELIVERED ◄─ SHIPPED ◄─ TESTED ◄───────── ASSEMBLING

any state before SHIPPED ─► CANCELLED
```

- Only **PAID** orders go to Cava, and only a payment confirmed by the gateway makes an order PAID. Unpaid orders never trigger a purchase.
- **Until PARTS_ORDERED** the customer or the store can cancel. The order leaves its batch, or the purchase request gets a new revision.
- **From PARTS_ORDERED until shipping** the customer can still cancel, and the parts already bought become **spare parts**.
- Any cancellation before shipping is **refunded in full**, price and delivery fee (C, D5, Q20; pending the lawyer).
- After delivery the 7-day right of withdrawal applies (§5.3).
- **SHIPPED** is shown to the customer by delivery method: "Saiu para entrega" for personal delivery, "Disponível para retirada" for workshop pickup.
- Every order keeps its **promised date**; a daily job flags orders at risk (expected date > promise).

### 5.5 Service area and delivery methods (B1)

- The site is nationwide. The **service area** is the union of the circles (coordinates + radius) of the active `AssemblyCenter`s; the MVP has one.
- A CEP is **serviceable** when it is inside the radius of its nearest center, or when it is on the allow-list, whose entries name their center and distance band (Q17).
- Creating an order needs a serviceable CEP, checked again in `core`.
- CEPs are geolocated with AwesomeAPI, with BrasilAPI as fallback and a cache.
- Delivery goes through the **`DeliveryMethod`** port, with two implementations: **personal delivery**, with a fee and days per distance band, and **workshop pickup**, built but off by default. The order locks its method, band, fee and days.
- There is no carrier or tracking in the MVP; they come with milestone MN.
- The **early CEP check**, before checkout, exists only for the MVP. It lives in `bff-web` behind `tatudaki.web.early-cep-check.enabled`, on by default (Q22).

---

## 6. Purchase requests to Cava over the relay and Kafka

### 6.1 Flow

```
 Store                          Relay (local)               Kafka                    Cava
 ─────                          ─────────────               ─────                    ────
 Order PAID → batch closes
 event saved with the change
        │
 gRPC API ◄── query pending ─── every 15 s
                                publish in order ─────────► purchase-requests ─────► CreateBuyPlan
 gRPC API ◄── confirm ───────── after the broker ack        quote-requests                │
                                                                                          ▼
 gRPC API ◄── ingest ────────── save, commit offset, ◄───── cava.buy-plans ◄───────── plan, quote,
 apply to orders and prices     retry until accepted        cava.quotes               purchases
                                                            cava.purchases-recorded   recorded
```

- Topic names are shortened in the diagram; the full names are in §6.2.
- The store never talks to Kafka and never calls the relay. The **relay**, a small local app, calls the store's gRPC API and bridges Kafka both ways (D1, D1.a).
- Delivery is at-least-once. An event is confirmed only after the broker ack; the relay stops at the first failure and keeps the order (D1.b).
- gRPC uses TLS and a rotatable bearer token.
- Batching happens inside the store, so paid orders need no topic.

### 6.2 Topics and messages

| Topic | Direction | Content |
|---|---|---|
| `tatudaki.purchase-requests` | store → Cava | request id, batch id, `revision` (a higher one replaces the previous), **deadline** (latest date parts must reach the workshop), lines: quantity, accepted product identifiers (main + alternatives), `used_allowed` (false in the MVP), `refs` (which orders each line serves) |
| `tatudaki.quote-requests` | store → Cava | the same kind of lines, in quote mode; nothing is bought |
| `tatudaki.cava.buy-plans` | Cava → store | request id, plan id and version, status, source orders (items, coupons, payment, shipping, cashback), pay now, real total, expected arrival per item, late items, unfulfillable lines, data as-of |
| `tatudaki.cava.quotes` | Cava → store | the same content as a plan, for a quote request |
| `tatudaki.cava.purchases-recorded` | Cava → store | plan id, source orders actually placed, real amounts, tracking of parts if any |

Rules for all messages:
- Typed **Protobuf**, package `tatudaki.contracts.v1`, one message type per topic, defined only in `contracts/`; the exact fields are decided there (M7-1). Confluent wire format with Apicurio Registry. Fields are only added, and numbers are never reused.
- Money as decimal strings in BRL, never floats (same rule as Cava).
- **Idempotent consumers:** every message has a unique `message_id`; reprocessing the same id does nothing.
- v1 has **no destination CEP and no assembly-center field**: the workshop CEP is a Cava setting (B1). No customer CEP, address or personal data crosses.
- The store saves each event in its **integration-event store**, in the same database transaction as the business change. No lost or phantom purchase requests if the app crashes.
- Keys are UTF-8 strings: the batch id for purchases and the request id for quotes, so related messages stay in order.

### 6.3 Batching for better deals

Buying parts for several PCs at once helps Cava reach free-shipping thresholds and coupon minimums and use one order per store. Batching trades a little time for money, so it is bounded by the deadline:

A batch **closes** when the first of these happens:
1. **Size:** it reaches N = 3 PCs, or
2. **Time:** the oldest order has waited T = 2 business days, or
3. **Deadline guard:** waiting longer would put any order's promised date at risk (promise − assembly − shipping − typical parts arrival − safety margin ≤ now), or
4. **Manual:** a person closes it from the admin screen.

Then the store merges the lines of all orders (3 PCs needing the same SSD = one line with quantity 3), keeps the mapping "line → orders" (`refs`) and sends **one** purchase request. When the plan comes back, parts are allocated back to orders (parts are interchangeable, so any unit fits any order of that configuration). An incomplete plan keeps its orders waiting and alerts the admin.

The batch window (0 to 2 business days) is already inside the delivery promise of §5.1, so batching never adds days the customer wasn't told about.

N and T are configurable; measure the saving per batch size and tune.

### 6.4 What this means for Cava

Cava is a desktop app that also accepts shopping lists entered by a person. To receive these messages it needs an **inbound adapter** (a Kafka consumer that calls `CreateBuyPlan`) and an outbound one that publishes plans. Both are planned in milestone **M7**, and its clean architecture allows them without changing the core. Shopping lists already have a **deadline** in Cava (M1-11). Cava works with Kafka off.

Kafka and Apicurio Registry run in **LocalPlatform** (D1.b.4). Kafka is more than an MVP strictly needs, but it keeps the store and Cava fully decoupled.

---

## 7. Path to in-stock PCs

Designed now so it's a new option later, not a rewrite.

- Every product has a **fulfillment mode**: `ON_DEMAND` (MVP, all products) or `IN_STOCK`.
- Ordering goes through a `FulfillmentStrategy` port: on-demand sends the order to the batcher; in-stock reserves a built unit and delivers in 1 to 2 days. Delivery estimate and site badge ("Pronta entrega") come from the strategy.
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
| **Realized gross margin per PC** = sale price − (parts cost paid − "cashback previsto") − internal delivery cost − payment fees − assembly. The cashback has its own line, because it is expected and not yet received (B3) | The model makes money |
| Quote vs real cost gap | Pricing buffer is right |
| Batch saving vs single-PC buy | Batching is worth the wait |
| % delivered by the promised date | The deadline promise is safe |
| Checkout drop-off at the "sob encomenda" step | Whether in-stock is needed |
| Cancellations and withdrawals | Hidden cost of on-demand |

---

## 9. Architecture (Kotlin, clean architecture)

The store is a **Kotlin + Spring Boot** app: Spring MVC with server-rendered Thymeleaf pages, htmx, Alpine.js and Tailwind (D4). The mediator is kediatR and handlers return Arrow `Either`. Same layering as Cava: dependencies point inward, the domain knows nothing about gRPC, the database or the web, and ArchUnit enforces it.

```
┌───────────────────────────────────────────────────────────────────────┐
│ FRAMEWORKS  web (site + admin) · gRPC server · DB · scheduler         │
│ ┌───────────────────────────────────────────────────────────────────┐ │
│ │ ADAPTERS  web controllers · gRPC relay API                        │ │
│ │           integration-event store · Postgres repositories         │ │
│ │           payment gateway · CEP geolocation · delivery methods    │ │
│ │           e-mail notifier                                         │ │
│ │ ┌───────────────────────────────────────────────────────────────┐ │ │
│ │ │ APPLICATION  use cases + ports                                │ │ │
│ │ │  PublishConfiguration · PriceProduct · EstimateDelivery       │ │ │
│ │ │  PlaceOrder · ConfirmPayment · CloseBatch · ApplyBuyPlan      │ │ │
│ │ │  RecordPurchases · AdvanceOrder · FlagOrdersAtRisk · Cancel   │ │ │
│ │ │ ┌───────────────────────────────────────────────────────────┐ │ │ │
│ │ │ │ DOMAIN  ProductLine · Product · Configuration · Component │ │ │ │
│ │ │ │ Spec types · CompatibilityRule · Price · Order ·          │ │ │ │
│ │ │ │ DeliveryPromise · PurchaseBatch · FulfillmentMode         │ │ │ │
│ │ │ └───────────────────────────────────────────────────────────┘ │ │ │
│ │ └───────────────────────────────────────────────────────────────┘ │ │
│ └───────────────────────────────────────────────────────────────────┘ │
└───────────────────────────────────────────────────────────────────────┘
```

**Ports**

| Port | MVP adapter | Later |
|---|---|---|
| `PurchaseRequestPublisher` / `BuyPlanListener` | integration-event store and gRPC API, bridged to Kafka by the relay | same |
| `CostEstimateSource` (quotes) | integration-event store and gRPC API, bridged to Kafka by the relay | same |
| `PaymentGateway` | Mercado Pago, PIX only | more |
| `DeliveryMethod` | personal delivery, workshop pickup (off by default) | carriers (milestone MN) |
| `CustomerNotifier` | e-mail | WhatsApp |
| `FulfillmentStrategy` | on-demand | in-stock |
| Repositories | PostgreSQL (LocalPlatform in development, Testcontainers in tests) | same |

Money is `BigDecimal` in BRL everywhere. Domain and use cases are tested without Kafka or a database (fakes), and compatibility rules have a test per rule. The contracts with Cava are the shared Protobuf definitions in `contracts/`, covered by a Kotlin-Python round-trip test.

**Layout**

```
store/
  core/             one package per bounded context (domain, application, infrastructure),
                    Flyway migrations and the integration-event store
  bff-web/          storefront and admin: Spring MVC + Thymeleaf + htmx + Alpine.js + Tailwind
  api-relay-grpc/   gRPC API that the relay calls
  app/              the Spring Boot application that assembles everything
```

### 9.1 Deployment (D6)

This is the target; the files come with M4-1, M7-5, ML-1 and ML-3. `product.md` §5 has the full description.

- The Compose project `tatudaki` (`deploy/compose.yaml`) runs `store`, `relay` and `cloudflared` on the external `localplatform` network.
- A **Cloudflare Tunnel** exposes the web app. No host port is published, and gRPC does not go through the tunnel.
- Releases work like ThesisInvestor's: GitHub release → workflow → private GHCR → `deploy/release.ps1`, with rollback through `-Version`.
- **Cava** is a native Windows desktop app outside the compose, without a CLI.

---

## 10. MVP scope and steps

These are the steps of the store itself. The build order is the milestone order of `product.md` §7, where the integration with Cava is M7.

| Step | What | Done when |
|---|---|---|
| 1 | Catalog: components with specs, products, versioned configurations, compatibility rules | Game Start/Plus/Master/Ultra published, each passing all rules |
| 2 | Protobuf contracts and quote flow with Cava | Store shows a cost estimate per configuration from Cava |
| 3 | Pricing and delivery estimate | Product page shows the PIX price and "entrega em X a Y dias úteis" for a CEP |
| 4 | Checkout with deadline acceptance + payment (PIX) | A real test order gets PAID |
| 5 | Batcher + purchase request + buy plan applied to orders | 3 test orders become one Cava plan, cost per order recorded |
| 6 | Order tracking, status messages, at-risk alerts, admin screen | A person moves an order to DELIVERED and the customer was informed at each step |
| 7 | "Últimas configurações vendidas" on product pages + MVP metrics report | Margin and on-time % visible per product |

Out of scope for the MVP: in-stock PCs, configurator (customer swaps parts), "monte pra mim", B2B quotes, used parts in customer machines, Mercado Livre storefront, carriers and tracking.

---

## 11. Open decisions

- **[DECIDE]** Product names (Game Start/Plus/Master/Ultra, armadillo names, or both).
- **[DECIDE]** Values of the target margin per tier, price-move buffer % and repricing threshold.
- **[DECIDE]** Gates for moving a product to in-stock (§7).

Settled elsewhere:
- The legal check of the deadline text, the refunds and the right of withdrawal is issue M8-15.
- Melhor Envio and other carriers move to milestone MN.
