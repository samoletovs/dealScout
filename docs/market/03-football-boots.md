# 3. Football boots — release cycles, price ladder, timing and size

> Part of the [market playbook](README.md). Research date: **2026-11-29**.
> Evidence tags: **[V]** verified on a brand, retailer or primary page · **[S]** secondary ·
> **[L]** leak or rumour (mostly Footy Headlines) · **[I]** inference ·
> **[Own]** measured by dealScout's own price log.
> Research limit: page fetches were blocked in the research sandbox. Brand and retailer
> facts come from dated search snippets, not full-page reads.

## 1. Bottom line

1. **Buy the previous generation.** This is the biggest lever we have measured.

   | Line | Superseded (median) | Current (median) |
   |---|---|---|
   | Mercurial Vapor | 16: **€140** | 17: €280 |
   | Superfly | 10: **€155** | 11: €296 |
   | Phantom | GX 2: **€100** | 6: €250 |
   | Copa Pure | 3: **€130** | 4: €204 |

   [Own, Aug–Nov 2026; one sample, not a law of nature]
2. **Brand sites now discount too, even on current generations.** On Black Friday 2026,
   Nike's EU country sites listed at **−50%**:
   - the superseded Superfly 10 at €139.99;
   - the **still-current** Phantom 6 (launched Jun 2025) at €134.99–139.99;
   - the **still-current** Tiempo Maestro (launched Jan 2026) at €124.99–129.99.

   Only the newest launch, Superfly 11 / Vapor 17 (June 2026), stayed at full price
   ([Nike BE](https://www.nike.com/be/en/w/black-friday-football-1gdj0z2phlm),
   [Nike DE](https://www.nike.com/de/w/elite-mercurial-football-schuhe-1gdj0z4f1bz9vmnhzy7ok)) [V].
3. **Two supersession events are close [L].**
   - adidas: Predator 27, the adiPURE line replacing Copa and an F50 "Stellar Flare" pack,
     dated 1 Dec 2026 to January 2027.
   - Nike: Hypervenom 4 replacing Phantom in **early May 2027**.

   When these land, Predator 26, Copa Pure 4 and Phantom 6 start to clear.
4. **Retailer "was" prices are not evidence.**
   - Which? (2025) found no retailer charging 58 of 160 Sports Direct reference prices
     ([Which?](https://www.which.co.uk/news/article/dodgy-pricing-tactics-at-sports-direct-may-be-breaking-the-law-ajikA1s0WjDi)).
   - The UK ASA upheld a related complaint on **2 Sep 2026**
     ([Gordons LLP](https://www.gordonsllp.com/timeline/retailers-use-of-rrp-found-to-be-misleading-by-asa/)) [V].
   - Compare against the brand's own price or our observed history, never the shop's "was".
5. **Size and soleplate decide a bargain as much as price does.**
   - Buy at most one size step ahead (§6).
   - Default to AG (or FG/AG) for Riga's artificial pitches (§7).

## 2. How boots are released

| Mechanism | How it works | Evidence |
|---|---|---|
| **New generation** | Nike Mercurial runs a two-year cycle anchored to tournaments: 2022 → Jul 2024 → 1 Jun 2026, days before the World Cup. Phantom and Tiempo run off-cycle: Phantom 6 in Jun 2025, Tiempo Maestro in Jan 2026. adidas moves faster: F50 Hyperfast in May 2026, Predator 26 in Dec 2025, Copa Pure 4 in Jan 2026. | [Nike newsroom](https://about.nike.com/en/newsroom/releases/built-for-speed-nike-unveils-new-mercurial-vapor-and-superfly-football-boots), [adidas news](https://news.adidas.com/world-cup-2026/adidas-unveils-f50-hyperfast-evo---its-lightest-ever-boot-to-feature-at-the-fifa-world-cup-/s/49537411-0e17-4960-87e8-5ec148df7408) [V] |
| **Colourway packs** | Footy Headlines counted 26 Predator and 20 Mercurial colourways in 2024, against 16 and 15 in 2022, roughly a new design every two weeks. Main packs open each year in early January. | [FH "Boot Overload"](https://www.footyheadlines.com/2025/04/boot-overload.html) [S] |
| **Tournament packs** | Land 3–4 weeks before kick-off. New generations appear on pitch before they go on sale. | [S] |
| **Special editions** | Player and collab editions cost €10–60 more and **discount less**: Nike United −30% and Haaland −40%, against −50% for mainline. | [Nike BE](https://www.nike.com/be/en/w/black-friday-football-1gdj0z2phlm) [V] |

### Current generation and what comes next (29 Nov 2026)

| Silo | Current (launch) | EU Elite RRP | Next |
|---|---|---|---|
| Nike Mercurial Superfly 11 / Vapor 17 | 1 Jun 2026 [V] | €289.99 / €269.99 FG-AG [V] | Packs only: Jan, Feb, Mar 2027 [L]. New generation probably **2028** [I]. |
| Nike Phantom 6 | 12 Jun 2025 [V] | €269.99–279.99 [V] | **Hypervenom 4, early May 2027** replaces it [L] ([FH](https://www.footyheadlines.com/2214853695/exclusive-reborn-nike-hypervenom-boots-called-nike-hypervenom-2027-hypervenom-4-high-cut-low-cut-launch-early-may-2027.html)) |
| Nike Tiempo Maestro | 22 Jan 2026 [V] | €249.99–259.99 [V] | Colourways; "27-28 New Season" pack in July 2027 [L] |
| adidas F50 Hyperfast | 7 May 2026 [V] | €269.99–279.99 [V] | Packs on 1 Dec 2026 and Jan 2027; no new generation leaked [L] |
| adidas Predator 26 | 1 Dec 2025 [S] | €280 [V] | **Predator 27**, first pack Dec 2026 or Jan 2027 [L] ([FH](https://www.footyheadlines.com/2026/02/exclusive-next-gen-adidas-predator-2027.html)) |
| adidas Copa Pure 4 | Jan 2026 [S] | €230–240 | **adiPURE replaces Copa**, Dec 2026 or Jan 2027 [L] |

`data/football_boots.yaml` (last verified 2026-08) matches the current column. Phase 1.3 of
the [roadmap](../agent-roadmap.md) adds the "next" column as data.

## 3. The discount curve of a flagship boot

The pattern below combines cross-sectional snapshots with our own log. It is not a clean
time series [I]:

```
age of colourway ─►  0–6 months      6–12 months       10+ months          ~2 years, broken sizes
Nike                  0% (full)       −30…−40%          −50% plateau        −55…−65% (clearance)
adidas                −35% at ~8 wks  −40…−45%          −45…−50%            −55…−65%
```

- **Nike holds the current generation at full price** for about six months, then discounts
  in steps. It reaches a −50% plateau on its own sites once a boot is about 10+ months old
  [V/I].
- **adidas discounts sooner.** An F50 Hyperfast Elite colourway was −35% about eight weeks
  after launch on idealo [V].
- **The deepest prices are end-of-line clearance of two-year-old boots with broken size
  runs.** Baltic examples from Aug 2026 [Own/`SOURCES.md`]:
  - Sportland Phantom GX 2 Elite €99;
  - Teamsport Legend 10 Elite and Vapor 16 Elite €120;
  - Sports Direct LV Superfly 10 Elite SG-Pro €96.
- **Autumn markdowns build steadily [Own].** Of adult-flagship listings first seen before
  10 Sep, the share sitting ≥10% below first-seen price grew:
  - **2–4%** in September;
  - **19–29%** in October;
  - **51–52%** in the Black Friday weeks.

### Black Friday 2026 in our own data [Own]

- **The low price was usually already there.** Of 556 boots with history ("same" = within
  ±2%):
  - **68%** were at the same price as their earlier low;
  - **21%** set a new low;
  - **12%** had been cheaper before, by a median of 7%.
- **The shop that moved first moved two weeks early.** Pro:Direct cut **218** prices on
  **12 Nov**, with a median cut of 14%.
- **Local listed prices did not move.** komanda.lv, sportland.lv and futbola-apavi.lv held
  their listed prices. In-cart and loyalty discounts are invisible to the log.

**Lesson:** for boots, Black Friday is a *deadline*, not a *discount*. The deal usually
arrived in October or mid-November, and the price log can tell you whether it already has.

## 4. Price ladder (delivered price to Latvia; add shipping to the shelf price)

| Rung | Adult Elite (RRP €250–290) | Junior Elite (RRP €120–130) |
|---|---|---|
| **Normal sale — ignore** | −20–35% · **€175–230** | −20–30% · **€85–100** [I] |
| **Good — buy if size and plate fit** | −40–50% · **€135–165** (Nike −50% €125–140; adidas −40% €162) [V] | −35–40% · **€72–80** (kids F50 Elite €71.99–77.99) [V] |
| **Can't-miss — buy now** | **≤ €120, best €95–110** (−55–65%), superseded generations only [Own/V] | **≤ €60–65** (−50%+) [Own] |

Adjustments:

- **Special editions:** add €15–30 to each rung.
- **SG-Pro variants:** often cheapest, but they are the wrong plate for artificial turf (§7).
- **Never compare a junior Elite with an adult RRP.** The adidas junior Elite is a
  de-specced boot with a TPU plate and no Strikeskin.

**Market ladder ≠ household budget.** The junior hunt's config deliberately differs:

| | Config | Ladder | Effect |
|---|---|---|---|
| Adult Elite | Never above **€100** | "Good" is €135–165 | Only surfaces adult Elite at junior prices. Deliberately strict; it would have missed the −50% Nike boots at €125–140. |
| Junior Elite | Good up to **€100** | €85–100 is "normal sale" | Slightly generous. Lowering `good_offer` to about €80 would match the ladder. |

Both are the owner's call. Phase 2.2 of the roadmap derives the market rungs from the price
log automatically.

## 5. When to buy — boot calendar (Dec 2026 → Nov 2027)

| Window | What happens | Action |
|---|---|---|
| **Now – 3 Dec 2026** | Nike −50% on Elite boots past their launch window (Superfly 10, Phantom 6, Maestro). adidas.de sale runs to 3 Dec, with an extra checkout code on 27–30 Nov over €60. Pro:Direct members get 180 boots at ≥ −50%. | Buy only at the *good* rung or better, in the player's exact size and plate. Phantom 6, Maestro or Superfly 10 at −50% qualify. Don't wait for a further cut on boots already at the plateau. |
| **Dec 2026 – Feb 2027** | Predator 27 and adiPURE arrive [L]. January sales. | Watch Predator 26 and Copa Pure 4 Elite as they become superseded. Alert at **≤ €145 adult / ≤ €75 junior**. |
| **Mar – Apr 2027** | Latvian outdoor season starts [I]. | Buy the outdoor pair before April. Never pay RRP. |
| **May – Jun 2027** | **Hypervenom 4 launches; Phantom 6 starts to clear** [L]. Club season ends. | Expect the deepest Phantom 6 floors 2–3 months after supersession [I]. |
| **Jul – Sep 2027** | Nike "New Season" pack [L]. Summer sales. The Aug 2026 Baltic floors happened in this window [Own]. | **The main can't-miss hunting window.** Apply the size runway rule. |
| **Oct – Nov 2027** | Autumn markdown build-up. adidas Black Friday opened 29 Oct in 2026 [S]. | Compare against this year's log before trusting any Black Friday banner. |

## 6. Size — the runway rule

**Facts.**

- Nike labels EU sizes in halves (37.5, 38). adidas labels in thirds (37⅓, 38, 38⅔).
  One label step is about 4 mm [S/I].
- Adult Elite size runs start at EU 35–36, so retailers shelve small adult sizes under
  "Kids" [Own/`SOURCES.md`].
- In a longitudinal study, the peak increase in boys' shoe size came at about **11.5 years
  (SD 1.5)**, at about 2.6 sizes per year. Shoe size then did **not increase for at least
  one year after about 13.7 years (SD 1.0)**. That is a pause measured in the study, not
  proof that foot growth has ended. The shoe-size peak came about 2.5 years before the
  peak of *sitting-height* growth
  ([Scoliosis Spinal Disord 2011](https://europepmc.org/articles/PMC3034705)) [V].
  Secondary sources put the end of foot growth at 14–16, or 16–18 [S].
  Population averages say little about one child: **measure the player**.
- Fitting guides say football boots should be snug, with about 6–12 mm of toe room, and
  advise against sizing up for growth: blisters, bruised nails, studs in the wrong place
  [S].

**Rule of thumb [I] (not medical advice). Fit first, then growth, never the discount.**

- **Default: buy the size that fits now**, with about 6–12 mm of toe room in match socks.
- **At most one label step up** (+0.5 Nike / +⅔ adidas, about 4 mm), and only if all of
  these hold:
  - measured growth shows the player is still growing (≥ 0.5 size in the last 6 months);
  - the larger size still passes the fitting check (toe room in range, heel locked);
  - the boot will be worn within about 3 months.
- **Never two steps ahead.** It fails the fitting guidance, however cheap the boot.
- Re-measure every 8–12 weeks.
- A €100 Elite that is too big is a worse buy than a €140 one that fits. Sportland and
  komanda.lv let you try on.

Whether small sizes are over-represented in clearance is **unproven**: youth and women's
buyers compete for the same sizes. Our own log does not show it this autumn. The only adult
flagship at ≤ €100 in the hunt's sizes was one SG-Pro boot (the wrong plate), and there has
been none since early October [Own].

## 7. Soleplate — AG first in Riga

- Riga youth competitions run summer and winter rounds plus an indoor league.
  Autumn 2026 U-11/U-12 rounds were played on **artificial pitches**, and new 3G pitches
  are being built ([LFF](https://lff.lv/zinas/19306/rigas-jaunatnes-rudens-meistarsacikstes-triumfe-sk-supernova-un-fs-metta/)) [V].
- **AG (or FG/AG)** is the default for 3G/4G pitches. FG is for natural grass only. SG is
  for wet natural grass and is wrong on turf. MG is a one-pair compromise, mostly in
  takedown tiers [S/I].
- For winter halls, **buy a cheap indoor (IC) or turf (TF) shoe** rather than wearing Elite
  boots indoors. Kids' indoor shoes cost about €28 on sale [V].
- AG and FG are usually discounted the same at Nike (−50% both). Some specialists discount
  them differently, so check the exact variant [V].

## 8. Where the genuine deals come from

| Channel | Why | Watch out for |
|---|---|---|
| **Nike.com EU sites** (BE/NL/DE…) | −50% on Elite boots past their launch window, current or superseded [V] | Delivery to Latvia unverified. Geo-blocking rules allow buying "like a local" ([chapter 2 §7](02-latvia-and-cross-border.md#7-buying-cross-border-into-latvia)). |
| **adidas.com + adiClub** | Members' pre-sale (16–19 Nov 2026), extra checkout codes [S] | Codes apply in the cart, so price logs miss them. |
| **Pro:Direct (IE)** | Deepest catalogue, member prices, exact EU sizes via JSON [V/Own] | Prices move in waves (12 Nov). |
| **Fútbol Emotion (ES)** | −35–48% on adidas Elite; colourways the Baltics never get [V] | Shipping to Latvia quoted per order. |
| **11teamsports (DE)** | Best-trusted (4.6/5, 12k+ reviews), about €10 to Latvia [Own] | — |
| **Sportland / Teamsport (LV)** | Official Nike distributors; deep clearance; try-on [Own] | Inflated "was" prices of €330–350. |
| **komanda.lv (LV)** | Official adidas dealer, try-on [Own] | Sells at RRP; judge on absolute price. |
| **Nike partner value stores in Riga** (Olimpia, Origo) | Listed in Nike's store directory ([Nike](https://www.nike.com/pr/retail/directory/letonia/latvia)) [V] | Boot stock unverified; visit before relying on them. |
| **Vinted (LV/LT)** | Kids outgrow boots. Nearly-new Elite seen at €12–35 [V, n=2] | Verify the style code and plate; avoid marketplaces for new "Elite" at implausible prices (counterfeits). |
| **R-GOL** | — | **Avoid**: 1.6/5 Trustpilot, cancellations after payment [Own]. |

**Counterfeit check** [S]:

- Match the **style code** (e.g. `DJ2837-700`) and colourway to the brand's own listing.
- Compare the box label with the tag inside the boot.
- Check stud layout, glue lines and left/right symmetry.
- Pay with buyer protection.

## 9. Signals the agent should watch

1. **Launch calendars** — Footy Headlines boot calendars [L], confirmed against
   about.nike.com and news.adidas.com. These feed `expected_successor` (roadmap 1.3).
2. **First sighting of a new generation** at a tracked shop (Predator 27, adiPURE,
   Hypervenom 4). This starts the clearance clock on the generation it replaces.
3. **Member windows** — adiClub pre-sales, Pro:Direct member pricing.
4. **Price-log thresholds** — alert on −55% or better *against the brand's price*, or on a
   new low over the history we actually hold. The raw log keeps 180 days; year-long lows
   need the durable rollups of roadmap 2.1. Ignore retailer "was" prices.
5. **Stock depth** — "only one size left" means last chance, or deepest discount.
6. **Cross-shop dispersion** — an offer far below the median is usually a marketplace
   seller to vet.
7. **Second-hand alerts** — e.g. "Mercurial Elite 38", set by hand on Vinted. Don't scrape
   it.

## 10. Gaps

- No true price time series from brands yet. Our own log is three months old.
- Not verified here:
  - Nike Factory Stores in Poland or Germany;
  - whether Nike.com country sites deliver to Latvia;
  - Latvian Black Friday cart promotions.
- Leaked dates slip. adidas dates moved between Dec 2026 and Jan 2027.
