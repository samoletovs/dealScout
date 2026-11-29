# Market playbook — how retail works in the EU and Latvia, and how to use it

> **Why this exists.** dealScout started as a deal sniper. To become a buying co-pilot for
> a household in Riga, the agent and its owner both need to know *how the market moves*:
>
> - when prices fall;
> - where unsold stock goes;
> - which channels a private buyer can reach;
> - what the law lets you check;
> - what changes if this ever becomes a small business.
>
> **Research date:** 2026-11-29 (Black Friday weekend), from five parallel research threads
> plus dealScout's own price log (101,592 observations, Aug–Nov 2026).
> **Not legal or tax advice.** Items marked ⚖️ need a Latvian accountant or lawyer.

## The twelve rules (if you read nothing else)

1. **Buy the previous generation or season.** It is the biggest lever we have measured.
   In our Aug–Nov 2026 sample, superseded Elite boots had a median price **36–60% below**
   the current generation ([ch. 3](03-football-boots.md)).
2. **Black Friday is a deadline, not a discount.**
   - In our log only **21%** of boots hit a new low on Black Friday; **68%** merely
     matched an earlier low.
   - Which? (UK, mostly non-fashion) found only **22%** of Black Friday deals at the year's
     lowest price ([ch. 1 §4](01-how-retail-works.md#4-when-prices-are-actually-lowest)).
3. **The real lows are clearance windows:** 26 Dec → February, and late June → August. For
   boots, add the October–November build-up ([ch. 1 §9](01-how-retail-works.md#9-cheat-sheets)).
4. **A shop covers its product cost until about 50–60% off.** Deeper than that means old
   stock, broken sizes, made-for-outlet goods or a deliberate loss. Check before you
   celebrate ([ch. 1 §2](01-how-retail-works.md#2-retail-economics-in-plain-language)).
5. **"Was" prices are marketing. The 30-day lowest price is the legal benchmark.** In
   Latvia, **41.57%** of audited discounts that printed it were not computed from it
   ([ch. 1 §8](01-how-retail-works.md#8-price-claims-the-law-you-can-use)).
6. **Outlet "−70%" is measured against RRP.** Compare with the brand's own sale price. A
   style code missing from the main catalogue hints at made-for-outlet stock.
7. **Some brands never discount. Watch where their surplus goes instead:**
   - A.P.C. Surplus −50%;
   - Asket Archive;
   - Sandro Archive −65…70%;
   - Via Jurmala, Italian outlet villages, pre-owned.

   See [ch. 4](04-menswear-brands.md).
8. **Members and newsletters get the first cut.** Massimo Dutti's member pre-sale opened at
   20:00 the evening before (seen in Spain). Tommy Hilfiger's members started on 18 Nov
   (seen in Germany). Subscribe; the agent reads the inbox.
9. **Buy inside the EU.**
   - Since 2026, non-EU parcels up to €150 pay **€3 duty + €2 fee per item line + 21%
     VAT**. Above €150 the normal tariff applies.
   - To beat a €100 German shoe, a UK shop must charge about **€72 or less ex-VAT**, and a
     US shop about **€57 or less before tax**, with typical shipping
     ([ch. 2 §7](02-latvia-and-cross-border.md#7-buying-cross-border-into-latvia)).
10. **Use your rights.**
    - The 14-day withdrawal right makes size bracketing legitimate. Return postage is
      yours unless the shop pays it.
    - Conformity claims run for 2 years.
    - PTAC audits fake discounts.
11. **Children's boots:**
    - buy the size that fits now, and at most **one size step ahead** if measured growth
      supports it;
    - choose **AG** for Riga's artificial pitches;
    - resell outgrown pairs privately on Vinted.
12. **Don't flip stock; sell information.**
    - B2B lots need a company and €3–6k a lot.
    - Elite-boot resale margins are about zero.
    - Vinted bans buy-to-resell, and 3+ resale transactions a year can make it economic
      activity in Latvia ⚖️.
    - The low-risk business is a disclosed deal-alert channel or an at-cost family club
      ([ch. 5](05-shopper-to-business.md)).
    - See an accountant **before** the first monetised link: EU affiliate commission can
      need VAT registration from the first euro ⚖️.

## Chapters

| # | Chapter | Answers |
|---|---|---|
| 1 | [How retail really works](01-how-retail-works.md) | The inventory waterfall, shop economics, the EU sale calendar, when prices are truly lowest, returns, the 2026 destruction ban, the 30-day price law |
| 2 | [Latvia, the Baltics and buying cross-border](02-latvia-and-cross-border.md) | Who runs which brands in Latvia, outlets from Riga, second-hand, your rights, landed cost from the EU/UK/US, the 2026 customs changes |
| 3 | [Football boots](03-football-boots.md) | Release cycles, what comes next, the discount curve, a price ladder, a buying calendar, size runway, soleplates |
| 4 | [Menswear brands](04-menswear-brands.md) | Each brand's sale rhythm, where its surplus goes, availability in Latvia, quality traps, top channels |
| 5 | [From smart shopper to (maybe) a business](05-shopper-to-business.md) | Which doors open to an individual, B2B stock-lots, resale economics, affiliate programmes, Latvian legal/tax lines, a staged path with experiments |

How dealScout turns this into behaviour: [`../agent-roadmap.md`](../agent-roadmap.md).

## Evidence and freshness

- **Tags.** Every chapter marks claims by evidence:
  - **verified** = seen in a primary or reputable dated source;
  - **secondary**;
  - **inference**;
  - **own data** = dealScout's price log.

  Research tools could not open full pages on the research date. "Verified" therefore
  means a dated excerpt of the source, which is why each claim keeps its link.
- **What rots, and how fast:**

  | What | How often it changes | Refresh |
  |---|---|---|
  | Sale dates, campaign mechanics, delivery fees | Every season | **Quarterly** |
  | Boot generations | Every 6–12 months; also kept in `data/football_boots.yaml` with `last_verified` | When a new generation is sighted |
  | Laws and thresholds (customs, DAC7, MUN, VAT) | Can change in any year; several changed in 2026 | **Before any business decision** |
  | Economics (margins, the waterfall) | Slowly | Yearly |

- **How to refresh:** re-run the same five research questions, keep the tags, and update the
  research date at the top of each chapter. Once roadmap items 1.1–1.2 ship, the calendar
  and channel facts move into `data/market/*.yaml`, where tests can check that every entry
  carries a source and a `last_verified` date.
