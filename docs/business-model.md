# TatuDaki: Business Model

> *"Tá tudo aqui."* One business, two products.

Status: aligned with the approved decisions by M1-13 (27 Dec 2026). Where this file differs from [product.md](product.md), `product.md` wins. Open questions are marked **[DECIDE]**.

---

## 1. The idea in one paragraph

TatuDaki sells **custom gaming and high-performance desktop computers** to Brazilian buyers. What makes it different is hidden behind the storefront: a **price search engine** (the "tatu") that digs through every Brazilian store and marketplace, new and used, to find the best price for each part. That lets TatuDaki buy components cheaper than competitors, build better machines for the same money, and react to price drops faster than anyone else.

- **Front of house (what customers see):** a PC store. *Product B: the TatuDaki store.*
- **Back of house (the secret):** the price search tool. *Product A: TatuDaki Cava (the digging engine).*

The customer buys a computer. The margin comes from the search tool.

---

## 2. The two products

### Product A: The price search tool ("Cava")

**What it is.** Software that continuously searches many sources for the lowest real price of computer parts (CPU, GPU, motherboard, RAM, SSD, PSU, case, cooler, monitor, peripherals) and tells the business what to buy, where, and when.

**Who uses it.** At first, only TatuDaki internally (purchasing and pricing). It is the competitive advantage, so it stays private. **[DECIDE]** later whether to open a limited consumer version (see section 6).

**Core functions**

1. **Catalog normalization.** Recognize that "RTX 4070 Super 12GB Galax 1-Click OC" on Kabum and "Placa de vídeo Galax 4070S" on Mercado Livre are the same item. Products are matched by codes (EAN/GTIN, manufacturer part number), brand and model. Component specs belong to the store catalog (Product B), not to Cava.
2. **Multi-source price collection.** Pull prices and stock from Kabum, Pichau, Terabyte and Mercado Livre in the MVP. Later:
   - Other Brazilian retailers: Amazon BR, Magazine Luiza, Americanas, Fast Shop.
   - Other marketplaces: Shopee, AliExpress (international, with import tax).
   - Used market: OLX, Mercado Livre used, Facebook Marketplace (where accessible), Enjoei.
   - Distributors and wholesalers (B2B price lists), once the business has accounts.
3. **True cost calculation.** Price on the page is not the real price. The tool computes **landed cost**: item + shipping to the workshop, minus the PIX discount, coupons and cashback. Import tax/ICMS comes later, with international sources.
4. **Price history and alerts.** Track every price over time. Alert when a part drops below its target buy price, or when a big sale starts (Black Friday, Prime Day, 11.11).
5. **Buy optimizer.** Given a shopping list from the store (parts, quantities, accepted alternatives), find the cheapest way to buy all of it: which source, coupon, payment and shipping. Choosing builds and checking compatibility belong to the store (Product B), not to Cava.
6. **Cost quotes for the store.** Answer the store's quote requests ("what would 1 unit of this configuration cost now?") so store prices and margins follow real costs.

Seller trust comes after the MVP (see `cava-architecture-and-mvp.md` §10).

**What it does NOT do (for now)**
- Buy automatically. A person approves each purchase.
- Show itself to customers. The store never says where parts were bought.

**Legal and technical notes**
- The MVP collects by browser scraping, politely: it respects each site's terms and robots.txt, limits its rate, and follows LGPD (no personal data of sellers stored beyond what's needed). Official APIs and affiliate feeds (Mercado Livre API, Amazon PA-API, Awin/Lomadee/Rakuten affiliate programs) come later as new connectors.
- Used parts do not go into customer machines in the MVP. If a used line is created later, its parts must be tested first.

---

### Product B: The computer store ("TatuDaki")

**What it is.** An online store (and later, possibly a small physical showroom/workshop) that sells assembled desktop computers in two lines:

| Line | Audience | Example use | Price range (indicative) |
|---|---|---|---|
| **TatuDaki Gamer** | Gamers, streamers | 1080p / 1440p / 4K gaming, streaming | R$ 3,500 to R$ 20,000+ |
| **TatuDaki Pro** | Professionals, studios, small companies | Video editing, 3D, CAD, AI/ML, software development | R$ 6,000 to R$ 40,000+ |

**How customers buy**
1. **Ready builds sold as products** (e.g. "PC Game Master"; armadillo names like "Tatu Bolinha", "Tatu Canastra" still possible), a tiered lineup from entry to flagship. Each product has a performance promise and a versioned configuration of components with stored specs; every order keeps the configuration it bought. **MVP: the only way to buy, all built on demand (no PC stock), with the delivery deadline shown before purchase.** The other ways below come after the MVP.
2. **Configurator (after the MVP).** Pick a base build and change parts, with live price and compatibility checks (compatibility by the store, prices from Product A).
3. **"Monte pra mim" (build it for me).** Customer states budget and use; TatuDaki proposes the best build. Great for non-experts.
4. **Business quotes (B2B).** Bulk orders for offices, studios and schools, with nota fiscal and invoicing.

**What the customer gets**
- Assembled, tested and stress-tested machine (burn-in report included).
- Clean Windows install (licensed) or Linux on request, drivers ready.
- Warranty: TatuDaki's own warranty on the whole machine (target 1 year), plus manufacturer warranty on new parts.
- Clear spec sheet. The MVP uses only new parts in customer PCs. **[DECIDE]** whether a separate value line with used/refurbished parts (e.g. "Recondicionado") comes later; its parts would be **always disclosed** and priced accordingly.
- MVP: personal delivery inside the service area around the workshop. Carriers and delivery to all of Brazil come with milestone MN.

---

## 3. How the two products work together

```
  Stores & marketplaces          Product A: Cava (private)            Product B: Store (public)
  (Kabum, ML, OLX, ...)  ──►  collect → normalize → true cost  ──►  build prices (no stock in MVP)
                                    → optimize                              │
                                          ▲                                 ▼
                                          └──── orders tell it what ◄── customer orders
                                                parts to buy now
```

1. Cava keeps a live view of the cheapest source for every part.
2. The store shows builds priced from Cava's current costs plus a target margin.
3. A customer orders and pays. The store groups paid orders into batches (for better deals, within the promised deadline) and sends one purchase request per batch, which reaches Cava through the relay and Kafka. Cava returns the buy plan: which parts, from which source, at what landed cost.
4. A person approves and buys. Parts arrive, the machine is built, tested, delivered.
5. Later (after the MVP proves margin): in-stock PCs for best sellers, and Cava flags **opportunistic stock buys** when a popular part drops well below its normal price.

---

## 4. Business Model Canvas

| Block | TatuDaki |
|---|---|
| **Customer segments** | (1) Brazilian gamers who want a good PC but don't want to build it. (2) Creative and technical professionals who need performance. (3) Small businesses and studios. |
| **Value proposition** | Better machine for the same money, or the same machine for less. Assembled, tested, with warranty. "The armadillo digs, you save." |
| **Channels** | Own website, Instagram/TikTok/YouTube (build videos, mascot content), Twitch/YouTube creator partnerships, word of mouth. Later: a Mercado Livre storefront as a second channel. |
| **Customer relationships** | Help choosing a build (WhatsApp support), post-sale support, upgrade offers later ("trade in your GPU"). |
| **Revenue streams** | (1) Margin on machine sales (main). (2) Assembly/service fee. (3) Extended warranty. (4) Upgrades and trade-ins. (5) Later: affiliate commissions or subscription from a public version of the search tool. |
| **Key resources** | The Cava engine and its price history data. Brand and mascot. A workshop with trained assemblers. Supplier relationships. |
| **Key activities** | Price monitoring, purchasing, assembly and testing, marketing, support. |
| **Key partners** | Hardware distributors (e.g. Aldo, Alcateia, Ingram Micro Brasil, official brand distributors), retailers' affiliate programs, payment (Mercado Pago, PIX), creators/streamers. Later (milestone MN): logistics carriers (Correios, Jadlog, Loggi). |
| **Cost structure** | Components (largest cost), labor, workshop rent, shipping and insurance, software/hosting for Cava, marketing, taxes (Simples Nacional at start), warranty reserve. |

---

## 5. Why this can win

- **Cost advantage.** Most small PC builders buy from one or two suppliers. TatuDaki buys from wherever is cheapest that day, so it can undercut or out-spec them.
- **Speed.** Price drops show up in TatuDaki's prices within hours, not weeks.
- **Data moat.** Every day the price history grows; it becomes hard for a newcomer to copy.
- **Brand.** A friendly, very Brazilian mascot in a market full of generic "gamer" brands with RGB and black.

**Main risks**
- Thin hardware margins and price swings (dollar exchange rate).
- Inventory risk if stock is bought ahead and prices fall.
- Retailer terms of use on automated price collection.
- Quality issues if used parts are mishandled.
- Working capital: parts are paid before the machine is delivered, and an order can still be cancelled and refunded until it ships.

---

## 6. Phases

1. **Phase 0, validation (now).** Build a minimal Cava that tracks about 50 items on 4 sources first, then about 200 parts on 4 to 6 sources. Sell first machines manually (Instagram + WhatsApp + simple site) to prove demand and margin.
2. **Phase 1, store launch (MVP).** E-commerce site (Kotlin app) with fixed builds sold as products, built on demand with a stated delivery deadline, priced from Cava quotes; orders reach Cava in batches through the relay and Kafka. Small workshop.
3. **Phase 1b, in-stock.** If the MVP proves margin, best-selling products move to in-stock ("pronta entrega"); configurator.
4. **Phase 2, scale.** More sources (including B2B distributors), opportunistic stock buying, B2B sales, Mercado Livre storefront.
5. **Phase 3, optional.** Release a public version of the search tool ("TatuDaki Busca") for consumers, possibly beyond computers, earning affiliate commissions. Only if it doesn't give away the store's edge.

---

## 7. Open questions

- **[DECIDE]** Final name for the search tool (working name: *Cava*). The store is named **TatuDaki** (Victor, 20 Dec).
- **[DECIDE]** Will there be a separate line with used/refurbished parts later? Customer PCs use only new parts in the MVP.
- **[DECIDE]** Will the search tool ever be public, or stay private forever?
- **[DECIDE]** Company structure and tax regime (MEI won't fit; likely ME under Simples Nacional).
- **[DECIDE]** Starting budget for initial stock and workshop.
- **[TODO]** Register TatuDaki at INPI and secure tatudaki.com.br / tatudaki.app.
