# 1. How retail really works — the inventory waterfall, the calendar and the law

> Part of the [market playbook](README.md). Research date: **2026-11-29**.
> Evidence tags: **[V]** wording or number seen in a dated excerpt of a primary or reputable
> source · **[S]** secondary, vendor or blog · **[E]** industry rule of thumb ·
> **[B]** background knowledge, not re-checked · **[I]** inference · **[calc]** arithmetic
> on cited figures · **[Own]** dealScout's own price log.
> Research limit: page fetches were blocked. Section 2's margin figures are the weakest
> evidence here.

## 1. The waterfall in one picture

Every unsold garment or shoe falls down the same staircase. Each step is cheaper, has fewer
sizes, and is harder to reach:

```mermaid
flowchart TD
    A["1 · Full price<br/>0% · all sizes"] --> B["2 · In-season promos, Black Friday<br/>−10…−25%"]
    B --> C["3 · End-of-season sale<br/>−30…−50%, deeper late"]
    C --> D["4 · Brand outlets / outlet villages<br/>'up to −70%' vs RRP"]
    C --> E["5 · Off-price (TK Maxx)<br/>20–60% below regular"]
    C --> F["6 · Flash sale & outlet e-commerce<br/>Lounge, Booztlet, YOOX"]
    D --> G["7 · Sample / staff / archive sales<br/>−40…−80%, in person"]
    E --> H["8 · Jobbers & stock-lots (B2B)<br/>10–30% of retail"]
    F --> H
    G --> H
    H --> I["9 · Export · donation · recycling<br/>(destruction banned for large firms from 19 Jul 2026)"]
```

**Seven things to remember:**

1. **Brands sell to shops 6–9 months ahead** [B]. ISPO, the sportswear fair, "opens the
   order season of the coming year" in November [V]. So a markdown is a *forecasting error
   being cleared*, not a cost calculation.
2. **A shop covers its product cost until roughly 50–60% off the shelf price** [calc].
   Deeper than that means old stock, broken sizes, made-for-outlet goods or a loss-making
   clearance (§2).
3. **Black Friday is mostly a deadline, not the low.** Which? (UK, mostly non-fashion) found
   only **22%** of 2025 Black Friday deals at the year's lowest price during the sales
   period. It separately reports 44% "equal to the lowest" [V]. In our own boot log only
   **21%** set a new low; **68%** merely matched an earlier one [Own].
4. **Official sale seasons exist only in some countries**: France, Italy, Belgium. Latvia
   has none, but shops must show the 30-day prior price (§3, §8).
5. **Outlet discounts are measured against RRP, not against what the item really sold
   for.** One McArthurGlen card read: RRP €575 → outlet €399 (−31%) → event €169 (−71%)
   [V/calc].
6. **From 19 Jul 2026 large brands may not destroy unsold clothing or footwear** [V]. Expect
   more stock in outlets, off-price, jobbers and donation [I] (§7).
7. **The law gives you a lie detector.** A "% off" must be computed from the lowest price
   of the prior 30 days. In Latvia, **41.57%** of audited discounts that showed that price
   were not computed from it [V] (§8).

## 2. Retail economics in plain language

### The season machine

**Order cycle** [B]:

| Season | Shown | Delivered to stores |
|---|---|---|
| Autumn/winter (AW) | Jan–Mar | Jul–Sep |
| Spring/summer (SS) | Jun–Oct | Dec/Jan–Mar |

- **Trade fairs** [B]: Pitti Uomo (Florence, January and June), CIFF Copenhagen, MICAM and
  Riva Schuh for footwear.
- **ISPO** moved from Munich to **Amsterdam RAI, 3–5 Nov 2026** [V].
- **Carry-over / never-out-of-stock icons** (Air Force 1, Samba, 501s) are re-ordered every
  season and **rarely discounted deeply**. Markdowns hit seasonal colours, trend items and
  superseded models [B/I].

**Sportswear runs on launch cycles.** Nike's Mercurial boots follow a roughly two-year,
tournament-anchored cycle. adidas refreshes faster. A new generation starts the clearance
clock on the old one ([chapter 3](03-football-boots.md)) [V/Own].

**Fast fashion holds less stock** [V]:

- Inditex inventories were about **8%** of annual sales at year-end (31 Jan 2026).
- H&M stock-in-trade was **17.8%** of rolling 12-month sales on 31 Aug 2026, against 16.4%
  a year earlier.
- More stock means more markdown pressure later [I].

### The price-floor table — how deep can a shop cut before it loses money?

Brands typically sell to retailers at **40–50% of the RRP before VAT** [E/B]: keystone
markup means the shop doubles its cost. VAT cancels out, so the shop covers its *product*
cost until roughly **(1 − wholesale share)** off the shelf price [calc]:

| Off the shelf price | Shop's product margin if wholesale = 40% | = 45% | = 50% |
|---|---|---|---|
| 20% | 50% | 44% | 38% |
| 30% | 43% | 36% | 29% |
| 40% | 33% | 25% | 17% |
| **50%** | 20% | 10% | **0%** |
| **60%** | **0%** | −13% | −25% |
| 70% | −33% | −50% | −67% |

This excludes rent, staff, logistics and returns, so the real break-even is shallower [I].

**How to read it:**

- **~50% off current-season mainstream stock is the normal floor.**
- **60%+ off** means one of four things:
  - old stock;
  - broken size runs;
  - made-for-outlet product;
  - a deliberate loss to free cash and shelf space.

  Check season, size and quality before celebrating.

**What the lower tiers pay:**

- **Off-price (TJX/TK Maxx):** "20–60% below full-price retailers" on a **31%** gross margin
  (FY2026) [V]. Its cost is therefore about 28–55% of RRP [calc]. That is close to normal
  wholesale: off-price wins by thin margins and opportunistic buying, not miracle prices [I].
- **Jobbers and stock-lots:** 10–30% of retail; German pallets 5–30%; B-grade mixed lots
  about €3 a piece [S/E].

**Why clearance clusters around year-ends.** Unsold stock is written down at year-end
(IAS 2) [B]. That pulls final markdowns ahead of each company's fiscal year-end [I]:

| Company | Year-end |
|---|---|
| Inditex | 31 Jan [V] |
| TJX | ~31 Jan [V] |
| H&M | 30 Nov [V/I] |
| Zalando, adidas | 31 Dec [B] |
| Nike | 31 May [B] |
| Frasers / Sports Direct | late April [B] |

**Discounting is growing** [V/S]:

- Bain estimates up to **40% of luxury goods** were sold at a discount in 2025.
- About half of fashion units now sell below full price, against 70–75% at full price
  historically [S].
- Some brands are now cutting back on promotions (McKinsey, State of Fashion 2026) [V].

## 3. The markdown calendar

| Market | Rule | Next dates |
|---|---|---|
| **France** | Statutory *soldes*, 4 weeks. Winter starts the 2nd Wednesday of January, or the 1st if the 2nd falls after the 12th. Summer starts the last Wednesday of June, or the penultimate if the last falls after the 28th. Online follows the same dates. Pre-sales ("ventes privées") run 7–14 days earlier [V/S] | **6 Jan – 2 Feb 2027**; **23 Jun – 20 Jul 2027** [V] |
| **Italy** | Regional *saldi*, up to 60 days, with pre-sale promotion bans in some regions [V] | **From 5 Jan 2027** (Lombardy to 5 Mar); summer from early July [V] |
| **Spain** | Free timing [V] | Traditionally about 7 Jan and 1 Jul; El Corte Inglés ran 7 Jan – 28 Feb 2026 [V] |
| **Belgium** | Nominal 2–31 Jan and 1–31 Jul, but a 2026 court ruling put the system in flux [V] | — |
| **Germany, Portugal** | Free timing (Germany since 2004) [V] | — |
| **Nordics** | *Mellandagsrea* from 26 Dec [B]. Sweden: stepwise cuts quote the price before the first cut [V] | 26 Dec |
| **Poland** | Discounts must use the 30-day low; actively enforced (§8) [V] | — |
| **Latvia** | **No statutory sale calendar.** Discounts must show the prior price; PTAC updated its guidance on 15 Jul 2026 [V] | Late Dec – Jan, late Jun – Jul [I] |

**Global events** [V]:

| Event | 2026 date |
|---|---|
| Black Friday | 27 Nov |
| Cyber Monday | 30 Nov |
| Singles' Day | 11 Nov |
| Amazon Prime Day | 23–26 Jun |
| Prime Big Deal Days | 6–7 Oct |

Latvia is absent from Prime's country lists, so a Latvian account probably can't use Prime
deals [I].

**Markdown depth by phase.** No EU retailer publishes it. The practical ladder [I/S]:

- **first cut −20…30%**;
- **second cut −40…50%**, usually 2–3 weeks later;
- **−55…70% only for old stock with broken sizes.**
- An **"extra X% off sale"** banner signals a second-stage markdown.

Observed points:

- Norway's 2026 Black Friday averaged 25.5% off, with 66% of clothing and shoes on a
  campaign price [V].
- A vendor benchmark puts the median advertised fashion discount in EU Black Friday 2025
  at 20%, the same as October [S].

**The size trade-off.** Middle sizes get the biggest allocation and sell first [S], so the
deepest cuts land on the ends of the size curve [I]. Our autumn 2026 boot log did *not* show
a small-size glut [Own]. Treat it as a hypothesis, not a rule.

## 4. When prices are actually lowest

| Study | Finding |
|---|---|
| **Which? (UK), Black Friday 2025** (published 24 Nov 2026; mostly tech and home, not fashion) | 756 products: only **22%** were at the year's lowest price in the sales period; 44% were "equal to the lowest"; **27%** were cheaper in the six months after, and **62%** cheaper or equal [V] |
| Which? 2022 / 2023 / 2024 | 98% / 92% / 83% of deals were the same price or cheaper at other times [V] |
| **idealo DE**, 10,000 products, Oct–Dec 2025 | Black Friday average saving **8%**, **sneakers about −16%**. 52% were cheaper on another November day. Prices rose after Black Friday in 99 of 100 categories [V] |
| **Prisjakt SE** | Black Friday 2025 averaged 22% off. **Pre-sale hikes:** over 57,000 of 540,754 products rose ≥10% in the month before 27 Oct 2026 [V] |
| **Test-Achats BE** | Only 30% of promotions were "really interesting" [V] |
| **Our own log (boots)** | Of 556 boots: **68%** equal to their earlier low, 21% a new low, 12% cheaper before. Pro:Direct moved first on 12 Nov [Own] |

What this means:

- **Use Black Friday as a deadline.** Buy only if today's price is at or below *your own*
  recorded low.
- **The real lows sit in the clearance windows**, January–February and late June–August,
  plus the October–November build-up [I].
- **Start logging in September.** Prices raised in October and "cut" in November are a known
  pattern.

## 5. Where unsold goods go — stage by stage

| Stage | Typical price | Reachable from Riga? | Notes |
|---|---|---|---|
| **Brand outlets and outlet villages** | "Up to −70%", **against RRP** | Via Jurmala (Piņķi), Sportland Outlets (Riga), Vilnius (claims 30–70%), Factory Warszawa, Designer Outlet Berlin | **Made-for-outlet product exists.** In the US, Consumers' Checkbook says over half of outlet goods are made for outlets [V]; German NDR documents lower-quality outlet lines [V]. *Tip:* a style code missing from the brand's main catalogue suggests made-for-outlet [I]. |
| **Off-price** | 20–60% below regular | TK Maxx has **673 European stores** but none in the Baltics; its German webshop doesn't ship abroad [V] | A travel channel: Poland, Germany |
| **Flash sale / outlet e-commerce** | Varies | **Lounge by Zalando** (needs a Latvian account), **Boozt/Booztlet**, YOOX (LV support page) [V] | The channel is under strain. Showroomprivé's 2025 GMV fell 10.6%. **THE OUTNET was sold** to The O Group on 30 Apr 2026 [V] |
| **Sample, staff and archive sales** | −40…−80%, in person | Danish archive sales (NN.07, Norse Projects), A.P.C. Surplus online ([chapter 5](05-shopper-to-business.md)) | Usually final sale |
| **Jobbers and stock-lots** | 10–30% of retail | B2B only; see [chapter 5](05-shopper-to-business.md) | Broken sizes; grey and counterfeit risk |
| **Export, donation, recycling** | — | Latvia exported $21.5M of used clothing in 2024, mostly to Belarus and Poland [V]; Humana LV shelves | The EU exported about 1.37 Mt of used textiles in 2023 [V] |
| **Destruction** | — | **4–9% of textiles put on the EU market are destroyed before use** (264–594 kt a year, Commission) [V] | Banned for large firms from 19 Jul 2026 (§7) |

## 6. Returns: the hidden supply

- **Return volumes are huge.** In Germany about one online parcel in four comes back,
  roughly 550m returned parcels in 2025. 12% of fashion e-tailers get more than half of
  their orders back [V].
- **Most returns are resold as new.** In 2018, returns were 79% resold A-grade, 13% B-grade
  and 4% binned. The average cost was €19.51 per return [V, old data].
- **January brings a wave of near-new stock.** Post-Christmas returns feed "B-grade",
  "returned" and warehouse-sale sections [I].
- **The ESPR destruction ban covers withdrawal-right returns** as "unsold" products [V].

**Your side of it:** the 14-day withdrawal right lets you return an online order, which
makes **size bracketing** legitimate: order two sizes, return one. Return postage is yours
unless the shop pays it. Zalando LV offers 30-day free returns; check each shop's policy and
count the return cost in the price.

## 7. The 2026 rule change: no more destroying unsold clothes and shoes

| What | Detail |
|---|---|
| **Law** | Ecodesign for Sustainable Products Regulation (ESPR), Reg. (EU) 2024/1781, Art. 25 + Annex VII (apparel, accessories, **footwear**) [V] |
| **Large companies** | Banned from **19 Jul 2026** [V] |
| **Medium companies** | From **19 Jul 2030**; micro and small firms exempt [V] |
| **Exceptions** (Delegated Reg. 2026/296) | Unsafe or non-compliant goods; IP infringement (counterfeits); unremovable logos; unrepairable damage; donation offered and refused [S] |
| **Disclosure** (Art. 24) | Large firms publish discarded-unsold numbers. The common format applies from **2 Mar 2027** [V/S] |
| **What brands must do instead** | "Prioritise keeping products in use by selling them (including through discounts or alternative markets), donating them" (Commission) [V] |
| **Textile EPR** (Directive 2025/1892) | Producer-responsibility schemes by **17 Apr 2028** [S/V]. Latvia has required separate textile collection since 1 Jan 2025 [V] |

**What it means for you, 2026–2030** [I]:

- **More surplus has to be *sold* or donated.** Expect bigger and longer clearances from
  large brands through outlets, off-price, jobbers and charity shops.
- **Brands will prefer controlled channels** (their own outlets, partner off-pricers)
  over deep public discounts, so surplus won't automatically get cheaper for you.
- **France is the test case.** It banned destruction in 2022. Donations rose, but now
  compete with commercial destocking [V].
- **A measurable test:** dealScout's log starts in Aug 2026, so it holds no pre-ban January
  to compare against. The honest comparison is **Jan–Feb 2027 vs Jan–Feb 2028**, using the
  durable rollups of [roadmap 2.1](../agent-roadmap.md), or external price trackers for
  earlier years.

## 8. Price claims: the law you can use

**The rule.** Art. 6a of Directive 98/6/EC (added by the Omnibus Directive 2019/2161, in
force since 28 May 2022): any announced price reduction must state the **"prior price"**,
the **lowest price the trader applied in the 30 days before the reduction** [V].

- **Commission guidance** (OJ C 526, 29 Dec 2021) [V]:
  - Earlier reduced prices count towards that 30-day low.
  - "50% off" is computed from that low, even if the last price was higher.
  - Each sales channel has its own low.
  - An RRP comparison must not look like a reduction.
- **CJEU *Aldi Süd*, C-330/23 (26 Sep 2024)** [V]: the reduction must be calculated from
  that 30-day low. The advertised sale price "cannot in fact be the same as that 'prior
  price', or be higher than it" (para. 27).
- **Latvia: Cabinet Reg. No. 178, point 14.1** [V]: the initial price is the lowest offered
  to any consumer in the last 30 days. For goods on sale for less than 30 days at that
  outlet, the window is the last **7 days**.

**Enforcement is real:**

| Country | Action |
|---|---|
| **Latvia** | PTAC's 2025 Black Friday sweep (15 Oct – 11 Dec 2025, 27 e-shops, 1.33m offers): only 36% of discounted offers showed a 30-day price, and **41.57%** of those were not computed from it. The previous sweep called 96% of observed discounted offers misleading [V] |
| **Poland** | UOKiK fined **Zalando PLN 30.9m** and Temu PLN 5.9m in Jan 2026 [V] |
| **Germany** | BGH (9 Oct 2025): the 30-day price must be clearly visible. OLG Hamburg enjoined About You's "−32%" claims (Mar 2026) [V] |
| **EU-wide** | Nov–Dec 2025 sweep: 30% of 314 online traders referenced discounts incorrectly [V] |
| **New law coming** | The Commission proposed a **Digital Fairness Act** on 11 Nov 2026, targeting reference-price tricks. It is a proposal, years from application [V/I] |

### The honest-discount test (for you, and for dealScout)

Let **L** = the printed 30-day low, **P** = the sale price, **W** = the struck-through
"was" price.

1. **Real discount** = (L − P) / L.
2. **P ≥ L** → no lawful reduction at all (*Aldi Süd* para. 27).
3. **Headline % computed from W, where W > L** → flag it as a misleading claim.
4. **Reduction announced with no 30-day line** → flag it. In Latvia only 36% showed one.
5. **Cross-check against your own 60–90-day log.** A price hiked more than 30 days ago and
   then "cut" is lawful but still fake.

**How shops label the 30-day low** [S] (the strings a parser looks for, roadmap 1.4):

| Language | Wording |
|---|---|
| LV | "Zemākā cena pēdējo 30 dienu laikā" |
| LT | "Mažiausia kaina per pastaruosius 30 dienų" |
| ET | "Viimase 30 päeva madalaim hind" |
| DE | "Der niedrigste Preis der letzten 30 Tage" |
| FR | "Le prix le plus bas des 30 derniers jours" |
| IT | "Il prezzo più basso degli ultimi 30 giorni" |
| ES | "El precio más bajo de los últimos 30 días" |
| PL | "Najniższa cena w ciągu ostatnich 30 dni" |
| SV | "Det lägsta priset under de senaste 30 dagarna" |

Decathlon LV shows it on discount tiles: "Zemākā cena 30 dienu laikā pirms atlaides" [V].

**If a Latvian shop gets it wrong:**

- Screenshot the page.
- Complain to the shop, citing Cabinet Regulation No. 178, point 14.1.
- Escalate to **PTAC**. Its sweep results come out around Jan–Feb each year.

## 9. Cheat-sheets

### Key numbers

| Metric | Value |
|---|---|
| Wholesale as share of RRP (ex-VAT) | ~40–50% [E/B] |
| Break-even markdown vs product cost | ~50–60% off [calc] |
| Off-price (TJX) | 20–60% below regular, 31% gross margin [V] |
| Jobbers | 10–30% of retail [S/E] |
| Black Friday average discount | DE 8% (sneakers ~16%); SE 22%; NO 25.5% [V] |
| Black Friday deals at year-low | 22% (Which? 2025, non-fashion) [V]; boots: 21% new low, 68% equal [Own] |
| Fake-discount rate | LV: 41.57% of offers showing a 30-day price; EU sweep: 30% of traders [V] |
| Outlet example | RRP €575 → €399 (−31%) → event €169 (−71%) [V] |
| Destroyed before use | 4–9% of textiles placed on the EU market [V] |
| Destruction ban | 19 Jul 2026 (large), 19 Jul 2030 (medium) [V] |
| Returns (DE) | ~550m parcels (2025); 79% resold as A-grade (2018) [V] |

### Month by month (EU fashion and footwear, from Riga)

| Month | What happens | What to do |
|---|---|---|
| **Jan** | France 6 Jan – 2 Feb 2027; Italy from 5 Jan; Spain about 7 Jan. Inditex and TJX year-ends. Post-Christmas returns | Buy next winter's coats, knits and boots. Wait for "extra % off" in late January. Check B-grade sections |
| **Feb** | Final winter reductions; spring/summer arrives at full price | Hunt winter leftovers in outlets; skip new-season stock |
| **Mar** | Italian sales end; Latvian outdoor season starts | Buy outdoor football kit before April |
| **Apr** | Quiet; outlets restock with winter leftovers. Frasers year-end | Check outlets for carry-over icons |
| **May** | Nike year-end (31 May); mid-season sales; successor launches | Watch superseded sports lines |
| **Jun** | Prime Day; French summer pre-sales; *soldes* from 23 Jun 2027 | Prepare the list; buy only time-critical items |
| **Jul** | France to 20 Jul; Italy, Spain, Belgium summer sales. Autumn/winter arrives at full price | Best window for summer clothing; look for second cuts mid-month |
| **Aug** | Deepest summer cuts. Our Baltic boot floors were measured in Aug 2026. Back-to-school | **Main sportswear and boot window**; kids' school shoes |
| **Sep** | Full-price autumn/winter | Buy only real needs; **start price logging** |
| **Oct** | Prime Big Deal Days; early Black Friday; pre-sale hikes | Log prices; distrust banners without history |
| **Nov** | ISPO (orders for next year); Singles' Day; first cuts about 12 Nov; Black Friday; Cyber Monday; H&M year-end | Buy only at your "good" rung, and only if at or below your own low |
| **Dec** | Pre-Christmas promotions; Boxing Day / *mellandagsrea* 26 Dec; French pre-sales | Gifts only; wait for January on winter items |
