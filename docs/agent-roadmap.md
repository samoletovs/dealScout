# From deal sniper to buying co-pilot — review and roadmap

> **Status:** proposal, 2026-11-29. Nothing in §5–§6 is built yet.
> **Companion:** the market research in [`docs/market/`](market/README.md) — how EU and
> Latvian retail actually works. This document is about what the *agent* should become.

## 1. Verdict

dealScout is an unusually honest **deal sniper** for one product class. It reads nine
retailers, knows that a €61 junior "Elite" is not a €280 adult Elite, ranks by landed cost,
remembers three months of prices and refuses to claim what it cannot check.

It is **not yet a buying agent**. It does not know:

- the market calendar;
- where unsold stock goes next;
- whether waiting will be cheaper;
- what each person needs and by when.

It also learns nothing from what is bought. Its wardrobe half (the favourite-brands
hunt) is dormant in CI.

The next step is **not more scrapers**. It is a *knowledge → memory → decision* layer on
top of the engine that already works.

## 2. What exists and works — keep it

| Capability | Where | Evidence |
|---|---|---|
| Tier-aware identity: adult vs junior flagship vs takedown, adidas numbered tiers, retailer title repair | `catalogue.py`, `data/football_boots.yaml` | 39 golden cases, 100% band accuracy (`python -m dealscout.eval`, 2026-11-29) |
| Three-state judging — an unstated attribute is *unknown*, not *failed* | `hunt.py` | tests + golden set |
| Nine Tier-1 retailers, exact per-size stock where a shop publishes it | `collector/`, `magento.py`, [`SOURCES.md`](../SOURCES.md) | per-source yields tracked in `yields.py` |
| Landed-cost ranking with source diversity | `shortlist.py` | weekly shortlist email |
| Honest price memory ("cheapest seen in 28 days") | `pricehistory.py` | 101,592 observations since 2026-08-26 on the `price-history` branch |
| Self-monitoring: source collapse, source admission, robots.txt, honest UA | `yields.py`, `qualify.py`, `collector/http.py` | documented incidents in `SOURCES.md` |
| Guardrails: no auto-buy, no credentials, user-agnostic config | `AGENTS.md` | 871 tests pass; CI green |

These are the right foundations for a bigger agent. In particular, the honesty rules
(*unknown stays unknown; every claim must be checkable*) are the main reason to trust its
advice, so every new layer below has to keep them.

## 3. What the data and the logs say (measured 2026-11-29)

### 3.1 First market lessons from our own price log

These numbers come from the `price-history` branch:

- 101,592 observations, 26 Aug → 28 Nov 2026;
- 204 observation timestamps (about one per run);
- 3,264 product URLs;
- 782 identity keys, of which 522 are in the current nine-field format and 260 in a
  legacy six-field one.

Almost all of it is football boots, because that is the only category the agent observes.
Sample-bound claims below describe *this* sample, not every season.

- **Black Friday 2026 was mostly not a new low.** We compared 556 boots that had at least
  10 days of history before 20 Nov and were still listed on 27–28 Nov. "Same" means within
  ±2%:
  - **68%** cost the same as their earlier low;
  - **21%** reached a new low;
  - **12%** had been cheaper earlier, by a median of 7%.

  Pre-sale price hikes were rare: only 8 of 792 products were priced above their
  late-October level in mid-November.
- **Black Friday starts early, and it starts at one shop.** Pro:Direct cut **218** prices on
  **12 November**, two weeks before Black Friday, with a median cut of 14%. Its other waves
  came on 19 Oct (80 cuts) and 25 Nov (55 cuts). Fútbol Emotion and Voetbalshop followed on
  13, 17 and 20 Nov.
- **Local listed prices did not move.** On komanda.lv, sportland.lv and futbola-apavi.lv,
  every one of 113 tracked products was at its earlier low on Black Friday.
  *Caveat: we read listed prices only. In-cart codes and loyalty discounts are invisible
  to us.*
- **Markdowns build through the autumn.** Take the 165 adult-flagship listings first seen
  before 10 Sep. Among those still listed in a given week (44–68 a week), the share sitting
  ≥10% below its first-seen price grew:

  | Period | Share ≥10% below first-seen price |
  |---|---|
  | September | 2–4% |
  | October | 19–29% |
  | Mid-November | 37% |
  | Black Friday weeks (wk 47–48) | 51–52% |

- **The generation effect is the biggest lever we have measured.** Median observed price
  of adult flagships, superseded generation vs current generation:

  | Line | Superseded | Current |
  |---|---|---|
  | Mercurial Vapor | 16: **€140** | 17: €280 |
  | Superfly | 10: **€155** | 11: €296 |
  | Phantom | GX 2: **€100** | 6: €250 |
  | Copa Pure | 3: **€130** | 4: €204 |

  In this sample the previous generation's median price was **36–60% lower**.
- **Cheap stock in a small adult size is rare.** We counted in-stock listings in the junior
  hunt's sizes (EU 37⅓ adidas / 37.5 Nike):
  - adult flagships at **≤ €100**: only one boot ever qualified, a Vapor 16 Elite **SG-Pro**
    at €100 (late Aug – late Sep). That is the wrong soleplate for this hunt, and there has
    been none since.
  - junior flagships at ≤ €100: 0–5 listings per week.

  In-size adult flagships priced above €130 went from none (mid-September to early October)
  to 17–21 a week in November. A hypothesis, not yet tested: that is new-season stock
  arriving at or near full price, with discounts on it coming later.

Method and caveats:

- A "price" here is the lowest price a URL showed that day.
- Survivorship applies: sold-out boots leave the sample.
- Google-discovered one-off sources were excluded from the Black Friday comparison.
- The scripts are not committed. The analysis is reproducible from the `price-history`
  branch, and Phase 2.1 below turns it into code.

### 3.2 Operational findings

| Finding | Evidence | Why it matters |
|---|---|---|
| **The wardrobe side is dormant but shows green** | The digest logs `mailbox not configured … skipping run` every three days (latest 2026-11-28 15:52 UTC). `watch.yml` is manual-only. CI loads `config.example.yaml`. | The favourite-brands hunt produces nothing. This is the same silent-success failure that `watch.yml` already fixed for itself. |
| **Paid discovery yields nothing** | `discovery/state.json`: 60/60 cycle attempts, 12 cached queries, **0** merchant links. Shortlist log: `0 live product(s) from 0 cached discovery link(s)`. | The stop-rule review in `SOURCES.md` was due **2026-10-11** and has no recorded outcome. By its own rule, retirement should be recommended. |
| **The feedback loop is empty** | Shortlist 2026-11-28: `parsed 0 feedback row(s)` | The agent cannot learn preferences, and the golden set cannot grow from real mistakes. |
| **Retailer "was" prices still steer the ranking** | Bands are absolute price ceilings, which is good. But the retailer's reference price drives the ranking score (`score = dpct + band bonus` in `hunt.py`), the "−70% (was €300)" line in the email and the fallback RRP gate when tier is unknown. `SOURCES.md` documents inflated "was" prices at Sports Direct. | An inflated "was" price pushes a boot up the list and overstates the saving. |
| **About 1 in 5 observations has no identity** | `boot_key` is empty for 20% of rows in Nov 2026, down from about 73% in Aug. | Those prices cannot pool across retailers. |
| **The sniper is narrow by design** | 28 Nov hunt: 1,568 candidates → 0 new. Shortlist: 103 kept, 25 confirmed in size, 78 size unknown. | It answers "is there a deal today?", never "when will there be one?". |
| **The public price log carries requested sizes** | Observations on the public `price-history` branch store the size that was checked (e.g. 37.33 / 37.5). | Harmless while the only hunt's sizes are already in `config.example.yaml`. **It would leak** once family members' sizes are added. |
| **The brand and channel lists have rotted** | Research on 2026-11-29 ([chapter 4](market/04-menswear-brands.md)) found: Ted Baker's EU shipping paused; no EU route found for Banana Republic; Baltman defunct; "Elegants" is a shoe atelier; THE OUTNET sold in Apr 2026. | Config facts need a `last_verified` too, exactly like the boot catalogue. |

## 4. The gap: what a buying agent needs that a sniper does not

| The owner's question | Today | Needed |
|---|---|---|
| Is this a good price? | Retailer % + own 3-month memory | A **price ladder** per identity class from our own data, plus the EU 30-day prior-price check |
| Buy now or wait? | — | **Calendar + markdown-wave history + stock depth + successor watch** → BUY / WAIT UNTIL / ALERT AT |
| Where should I buy it? | Landed cost across nine boot shops | A **channel map**: authorised, outlet, off-price, flash-sale, second-hand and non-EU (with customs) for every category |
| What do we need, for whom, by when? | One hunt per category | A **needs list** per person, with deadline, budget and (for children) size runway |
| What did I learn? | — | **Market journal** + monthly lesson + purchase ledger |
| Can this become a business? | — | Affiliate feeds, resale-value checks, a legal/tax checklist (see [chapter 5](market/05-shopper-to-business.md)) |

## 5. Target design

```mermaid
flowchart LR
    subgraph K[Knowledge · sourced, last_verified]
      CAL[calendar.yaml<br/>sale windows, depth]
      CH[channels.yaml<br/>where stock goes, costs, rules]
      CAT[football_boots.yaml<br/>tiers, generations, successors]
    end
    subgraph O[Observation]
      COL[collectors / feeds]
      NL[newsletters]
      OMN[EU 30-day prior price]
    end
    subgraph M[Memory]
      PH[price log]
      J[market journal<br/>waves, new lows, launches]
      PL[purchase ledger<br/>bought · fit · regret]
    end
    subgraph D[Decision · explainable rules]
      HD[honest discount]
      LAD[price ladder]
      BW[buy / wait / alert]
      LC[landed cost incl. customs]
    end
    subgraph I[Interface]
      SL[shortlist]
      MC[weekly market clock]
      BR[pre-sale briefing]
      ASK[dealscout.ask &lt;url&gt;]
    end
    NEEDS[needs per person<br/>size runway · deadline] --> D
    K --> D
    O --> M --> D --> I --> H{Human approves<br/>and buys}
    H -->|rating · purchase| PL
    J -->|monthly lesson| H
```

Rules that carry over unchanged:

1. **Every recommendation prints its evidence.** That means the calendar entry and its
   source, our observed low, or the shop's 30-day price.
2. **Unknown stays unknown.** A missing shipping cost, size or launch date is never guessed.
3. **Knowledge files carry sources and `last_verified`**, exactly like
   `data/football_boots.yaml`, because sale dates and channel facts rot.
4. **The engine stays user-agnostic.** People, needs and budgets live in private config.
5. **No unattended buying**, ever.
6. **Private data stays out of public outputs.** These live only in restricted storage:
   - needs;
   - people;
   - sizes;
   - purchases;
   - fit feedback.

   Never put them on the public `price-history` branch. Only market observations are
   publishable, and not the size a person asked for (§3.2).
7. **Three price questions, kept separate:**
   - **Legal discount:** the shop's own 30-day low on that channel, per the EU rule.
   - **Observed value:** our own history for the listing, and for the boot identity across
     shops.
   - **Affordability:** the absolute bands in config.

   A boot that is already cheap must not need an observed markdown to be recognised.

## 6. Roadmap

Each item is small enough to ship as one PR with tests. Effort is rough and assumes the
current pace.

### Phase 0 — make the current agent honest about itself (days)

| # | Change | Done when |
|---|---|---|
| 0.1 | **Decide paid discovery.** Recommended: `serpapi.enabled: false`, then record the review outcome in `SOURCES.md`. | The owner decides; the credits stop being spent. |
| 0.2 | **Make dormant paths loud.** `run_digest` should exit non-zero when the mailbox is not configured (as `run.py` already does for an unreadable watch list). Then either load the private config in CI from a secret or pause the wardrobe workflows explicitly. | No workflow reports success after doing nothing. |
| 0.3 | **Revive feedback.** Check whether the 👍/👎 links are clicked and whether the export is reachable. Add a lower-friction "bought / skipped / wrong" reply code. | ≥1 real feedback row per week; 👎s become golden cases. |
| 0.4 | **Stop ranking on the retailer's "was" price.** Score and display the discount against (a) the shop's printed 30-day low when there is one ([chapter 1 §8](market/01-how-retail-works.md#8-price-claims-the-law-you-can-use)) and (b) our own observed history for that listing. Show the retailer's "was" price only as a claim. Absolute bands stay as they are (rule 7). | An inflated "was" price no longer moves a boot up the list; golden cases pin both a fake and a genuine discount. |
| 0.5 | **Same-variant price and stock.** The Shopify reader pairs the *cheapest variant's* price with the set of available sizes (`collector/shopify.py`; flagged in `SOURCES.md`). Read the requested size's own price and availability together, everywhere. | No purchase advice (Phase 2) rests on a price that may belong to a different size. |

### Phase 1 — market knowledge (1–3 weeks)

| # | Change | Done when |
|---|---|---|
| 1.1 | `data/market/calendar.yaml` + `dealscout/calendar.py`: EU and Latvian sale windows with typical depth, source and `last_verified` ([chapter 1 §3](market/01-how-retail-works.md#3-the-markdown-calendar)) | The shortlist shows "next 6 weeks: …" with sources. |
| 1.2 | `data/market/channels.yaml`: each channel's waterfall stage, ships-to-LV, delivery/returns cost, customs zone, trust and data access. Extend `landed_cost` to non-EU shops with the conditions intact ([chapter 2 §7](market/02-latvia-and-cross-border.md#7-buying-cross-border-into-latvia)): <br>• the €3 flat duty only for consignments **≤ €150** sent via IOSS or post, 1 Jul 2026 – 1 Jul 2028; <br>• the normal tariff above €150; <br>• the €2 handling fee per line from 1 Nov 2026; <br>• 21% VAT; <br>• clearance fee if known. <br>Unknown route → "unknown". | A UK or US find shows a delivered price with its assumptions, or "unknown". |
| 1.3 | **Successor watch.** The catalogue gains `expected_successor` (confirmed/rumoured, source). The hunt records the first sighting of a new generation and raises "previous generation will clear" ([chapter 3](market/03-football-boots.md)). | The first sighting of a new generation produces one alert. |
| 1.4 | **30-day prior-price reader.** Store the "lowest price in the last 30 days" figure that many EU shops print, on the observation. Record its **benchmark type, shop/channel and period**: Zalando's "median price" and COS's "lowest historical price" are *not* the legal 30-day low. The label strings in nine languages (LV "Zemākā cena pēdējo 30 dienu laikā", DE, PL…) are listed in [chapter 1 §8](market/01-how-retail-works.md#8-price-claims-the-law-you-can-use). | Stored for every shop that prints it. Only an explicit 30-day label sets L; `P ≥ L` and `W > L` cases are flagged. |

### Phase 2 — the strategist (3–6 weeks)

| # | Change | Done when |
|---|---|---|
| 2.1 | **Market journal.** Derive weekly events from the price log into `price-history/journal/`: markdown waves per shop, new lows, stock-outs and new generations. Keep **durable monthly rollups** (min/median per identity per shop) beyond the raw log's 180-day / 200-point retention, so year-over-year questions can be answered. Send a monthly "what the market did" lesson. §3.1 is the first issue, done by hand. | Next year's calendar can say "last year Pro:Direct started 15 days early". |
| 2.2 | **Price ladder from data** (needs 0.5). Per identity class, e.g. *adult flagship, superseded generation*: p10/p25/p50 → normal / good / can't-miss. Config ceilings still apply. | Bands cite e.g. "p10 of 1,156 observations" instead of a hand-set €. |
| 2.3 | **Needs list.** Per person: item, size (+ growth runway for children), deadline and budget. **Kept in private storage** (rule 6). The digest ranks by need, not by deal. | Family and friends are added by config alone, and nothing personal reaches the public branch. |
| 2.4 | **Buy / wait / alert recommender** (needs 0.5). Explainable rules first, no ML. Inputs: price vs ladder, days to the next calendar event and its observed depth, stock depth (sizes left), deadline. | Every recommendation prints its reasons; golden cases cover each branch. |
| 2.5 | **`python -m dealscout.ask <url>`**: one product → identity, landed cost, price memory and calendar advice. | Any family member's link gets an honest answer in seconds. |

### Phase 3 — wardrobe coverage from licensed data (depends on approvals)

| # | Change | Done when |
|---|---|---|
| 3.1 | Apply as an affiliate publisher: Awin, and Adtraction for Nordic/Baltic retailers. The bRoom site is the natural publisher property ([chapter 5 §6](market/05-shopper-to-business.md#6-affiliate-marketing--the-legitimate-data-pipe)). **Gate:** if links will earn commission, settle registration, VAT and MUN with an accountant *before* the first monetised link. Services to EU businesses can require VAT registration from the first euro ⚖️. A data-only feed request needs no gate. | At least one feed covers the brand list (e.g. Boozt/Booztlet). |
| 3.2 | Wardrobe collectors from feeds, with fibre composition enriched from product pages. | Wardrobe shortlist ships weekly. |
| 3.3 | Turn the newsletter path on (IMAP secret), plus **sale-phase detection**: "extra 20% off sale" means the late phase. Subscribe the dealScout inbox to member programmes, since member pre-sale e-mails are the earliest signal (Massimo Dutti Feel at 20:00 the evening before, seen in Spain; Tommy Hilfiger members from 18 Nov, seen in Germany). | The digest says *which phase* a brand's sale is in ([chapter 4](market/04-menswear-brands.md)). |

### Phase 4 — family, friends and (maybe) a business

| # | Change | Done when |
|---|---|---|
| 4.1 | Shared needs board; group orders to clear free-shipping thresholds. | Two households served from one engine. |
| 4.2 | **Purchase ledger**: what was bought, where, at what price, how it fit. **Kept in private storage** (rule 6). | Per-brand size advice per person; regret rate tracked. |
| 4.3 | Business experiments only after the legal/tax checklist (accountant first ⚖️): transparent affiliate income, resale-value checks by manual sampling (no scraping of resale marketplaces), never grey imports. | Each experiment has a written hypothesis, a budget and a stop rule. |

## 7. Decisions needed from the owner

1. **Retire paid Google discovery?** Recommended: yes (§3.2).
2. **Wardrobe side:** run it in CI from a private config secret, or pause it explicitly?
3. **Notification channel:** which one do you actually act on — email, Telegram, other?
4. **Affiliate publisher applications** (Awin deposit; a publisher site): go or no-go? If
   monetised, the accountant comes first (VAT may apply from the first euro).
5. **First household users:** who are they, and what do they need in the next six months?
6. **Refresh the private config** with chapter 4's red flags:
   - Ted Baker, Banana Republic, Baltman, "Elegants";
   - the `theoutnet` channel.

   Also decide which member programmes the dealScout inbox should join.

The owner answered these on 2026-11-30; see §9.

## 8. How the owner keeps learning

- Read [`docs/market/`](market/README.md) in chapter order. The cheat-sheets at the end of
  each chapter are the short version.
- **Monthly:** the market-journal lesson (Phase 2.1). Until it exists, re-run §3.1.
- **Quarterly:** refresh `last_verified` on the calendar, channels and boot catalogue.
- **Every experiment:** write the hypothesis, the budget and the outcome. Most of what makes
  a buyer "not a regular buyer" is a record of what actually happened last season.

## 9. Decisions and execution plan (2026-11-30)

### Owner decisions

| # | Question (§7) | Decision |
|---|---|---|
| 1 | Paid Google discovery | **Retire it.** In the owner's words, "it is not bringing value". |
| 2 | Wardrobe side | Brand favorites are **managed from a chat** by the owner and his wife. The email digest is paused until a mailbox is configured. |
| 3 | Notification channel | A dedicated **dealScout Telegram bot**, with email as fallback (evaluation below). |
| 4 | Affiliate applications | **Deferred.** No monetised links. If revived, the accountant comes first. |
| 5 | First household users | The owner and his wife. |
| 6 | Config clean-up | Apply chapter 4's red flags. |

### Chat channel: an agentMode skill or a new Telegram bot

The owner asked for an evaluation. Facts checked on 2026-11-30:

- **agentMode** is the household's general assistant:
  - Azure Functions + Azure OpenAI; English, Latvian and Russian.
  - About 20 auto-discovered skills.
  - Water ordering that can place real orders, behind strict guards.
  - Tight model-spend caps.
  - An active autonomous development queue.
- **elvScout** is a dedicated Telegram scout that already works the way dealScout needs:
  - it sends cards with 👍/👎;
  - its criteria are edited in plain language by deterministic intents, with no model calls;
  - it has an invite flow and can publish to a channel;
  - it runs on Azure Functions + Table Storage, deployed by hand from Bicep.

| Criterion | agentMode skill | New dealScout bot |
|---|---|---|
| Setup | None: deployed, and the household already uses it | A BotFather token and one Azure Function deploy (about 20 minutes) |
| Fit | A conversational assistant | A scout that pushes cards and learns from taps |
| Noise | Deal cards mixed with reminders, water orders and briefings | Its own quiet chat |
| Risk | Shares blast radius and model budget with flows that place real orders | Isolated |
| Model cost | One model call per message | None (deterministic intents) |
| Growth | A private assistant only | The same bot can later publish a public deal channel |

**Decision: a dedicated dealScout Telegram bot on the elvScout pattern.** agentMode stays the
general assistant. A read-only bridge ("today's deals") can be added there later if wanted.

### Privacy architecture

- **Public engine** (this repo, GitHub Actions): boots hunts, the public price log and market
  knowledge. When configured, it posts boots deal cards to the bot.
- **Private household service** (the bot, an Azure Function) holds:
  - the chat;
  - each person's brands, sizes, needs and watched pages;
  - private wardrobe runs;
  - the feedback and purchase ledger.

  This data never enters this public repo, its Actions logs, its artifacts or the
  `price-history` branch.

### Execution sessions

| Session | Roadmap items | Base |
|---|---|---|
| S1 Ops | 0.1 retire Google; 0.2 loud digest; config clean-up | `main` |
| S2 Honest prices | 0.4 and 0.5 | `main` |
| S3a Household bot | Chat, invite, profiles, cards, feedback and purchase ledger, engine API, infrastructure (covers 0.3, 2.3, 4.1 and 4.2) | `main` |
| S3b Private wardrobe | Sale-page sources, fibre parsing, wardrobe runs inside the bot | S3a |
| S4 Market knowledge | 1.1, 1.2, 3.3 | S2 |
| S5 Signals | 1.3, 1.4 | S4 |
| S6 Strategist | 2.1, 2.2, 2.4, 2.5, and `/ask` in the bot | After S3a–S5 |

Phase 3.1 (affiliate) is deferred by decision 4. Watched brand sale pages replace 3.2's
feeds for now. Phase 4.3 stays a human decision.

**Owner-only steps:**

- approve CI runs and merge pull requests;
- create the bot in BotFather;
- deploy the Azure Function;
- set the repository secrets;
- delete the `SERPAPI_KEY` secret;
- optionally, create an IMAP app password for newsletters.

Status is added here as sessions land.
