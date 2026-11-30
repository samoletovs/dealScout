# Sources

The retailers dealScout monitors, and — just as important — the ones it cannot.

A source earns a place here by passing three tests, each **measured by fetching the shop**
rather than inferred from its reputation:

1. **Reachable.** A politely-headed GET succeeds. Bot protection (Cloudflare, Akamai,
   DataDome) makes a shop unmonitorable however good its stock is.
2. **Stocks true Elite.** The flagship tier, adult RRP over €200 — Nike *Elite*, adidas
   *Elite*, Puma *Ultimate*, Mizuno *Made in Japan*. A shop carrying only Academy / Club /
   League / Pro takedowns is not a source for this hunt. Proven with a named product.
3. **Readable per-size stock.** Ideally exact ("EU 37⅓ is in stock"); at worst a price
   with no sizes, which the judge caps at 🟡 *verify on click*.

Two notes on tier, both of which have caused wrong conclusions here before:

- **"SG-Pro" and "AG-Pro" are soleplates, not tiers.** `Phantom GX II Elite SG-Pro` is a
  genuine Elite boot. The tier trap is a model like `Vapor XVII Pro FG`.
- **A junior Elite lists at €120–130, not €200+.** The RRP > €200 bar qualifies the
  *shop* (it proves the flagship line is carried); it is not a filter on the boot bought.

Last verified: **2026-08-27**.

**Two other things here go stale, and differently.** The retailer facts above rot slowly —
a shop changes platform or stops shipping to Latvia perhaps once a year. The *boot*
catalogue in `data/football_boots.yaml` rots on a season: it records which generation of
each model line is current, and every brand supersedes its flagship annually. It carries
its own `last_verified` for that reason. When a boot the tool surfaces is labelled
`current generation` and obviously is not, that file is the place to look — not the
parsers, which will still be reading the page correctly.

Per-source yields are watched automatically. `dealscout/yields.py` records how many
products each source returned each run and warns when one falls to half its own recent
median, which is a much earlier signal than waiting for a source to reach zero — and a
more honest one, since a collapse to zero looks identical to a broken reader and once
caused this tool to accuse two healthy retailers of being down.

---

## Tier 1 — monitored

Wired into the hunt and read on every run. The **How stock is read** column says how much
each one can answer without a click: a source that states per-size stock can settle a buy
decision outright, and one that states only a price is capped at 🟡 *verify on click*.

| Source | Country | Platform | How stock is read | Trust | Elite proof (measured) |
|---|---|---|---|---|---|
| **11teamsports.com** | 🇩🇪 DE → LV ~€10 DHL | Shopware 6 | one ld+json `Product` block per size | **4.6/5, 12k+ reviews** | Superfly Elite €277–295; Elite is a `serie=` facet |
| **sportsdirect.lv** | 🇱🇻 LV — Frasers Group; the owner's **main shop**, and the one he orders from | listing anchors (`parse_html_links`) — 60 links, names carry the brand; no sizes, so 🟡 only | Frasers Group | Nike Mercurial Vapor 16 Elite €171; Superfly 10 Elite SG-Pro €96 |
| **prodirectsport.ie** | 🇮🇪 IE (CZ warehouse) | Shopify | `/products.json` — one request per collection | 4.0/5, **175k+ reviews** | New Balance Furon V9 Elite FG, RRP €230; Superfly XI Elite €289.99 |
| **komanda.lv** | 🇱🇻 LV — shop at Duntes iela 7, Rīga | Shopify | `/products.json` | official adidas Baltic dealer | adidas Predator Elite FT FG €280; Copa Pure IV Elite €240 |
| **futbola-apavi.lv** | 🇱🇻 LV | OpenCart | rendered size boxes (`read_size_boxes`) | small specialist, unrated | Nike Tiempo Maestro Elite FG €250 (RRP €270) |
| **teamsport.lv** | 🇱🇻 LV — **official Nike distributor since 1998**, free shipping >€50, Rīga pickup | Magento 2 | listing tiles for discovery, then the product page's `jsonConfig` swatch blob for **exact per-size stock**, converted US→EU (`read_magento_swatch`) | authorised channel, zero authenticity risk | Legend 10 Elite SG-Pro €120 (was €330); ZM Vapor 16 Elite KM FG €120 (was €350) |
| **sportland.lv** | 🇱🇻 LV — ~80 Baltic stores, official Nike Baltic distributor, **try-on before buying** | Magento 2 / ScandiPWA | its own **GraphQL API**, discovery via sitemap (`magento.py`) — no sizes, so 🟡 only | Frasers Group backing | Nike Phantom GX 2 Elite €99 (was €330); adidas Predator Elite FG €104 (was €260) |
| **voetbalshop.nl** | 🇳🇱 NL → LV **€24.99** ("Other - Europe") | Magento 2 | rendered listing tiles *with a size swatch* (`parse_product_tiles`) — **exact per-size stock** | large NL specialist | adidas F50 Hyperfast Elite Laceless FG €223.99 (RRP €279.99); Nike ZM Superfly 11 Elite FG €289.99 |
| **futbolemotion.com** | 🇪🇸 ES → LV, cost quoted per order | custom | ld+json on the listing — no sizes, so 🟡 only | 4.0/5, replies to 96% of negative reviews | Superfly 11 Elite AG-Pro €289.99; F50 Elite FG L-Tech €279.99 |

**11teamsports** is the best-trusted retailer in the whole segment — eleven teamsports
GmbH (JCK Holding), 66+ stores across 19 countries, and the highest Trustpilot score here
by a wide margin, with returns praised specifically. For a €250+ boot that might not fit,
this is the safest place to send the owner.

**prodirectsport.ie** is the deepest catalogue and the only source pairing a large sale
range with exact EU sizing. Its rendered pages show *UK* sizes — read the JSON, not the
page. The 4.0 score rests on 175,000 reviews, the largest sample in this survey.

**sportsdirect.lv is the shop the owner actually orders from, and this file told the tool
not to read it — for a reason that was never measured.** Until 2026-08-28 it sat under
*Blocked* with the note "an IP-level Akamai tarpit … CI runners are datacentre IPs and
will be blocked too. Do not wire it in." The first half was a real local observation. The
second was an inference, and it was wrong. Measured on a GitHub runner, one category page,
four clients:

| client | result |
|---|---|
| `BROWSER_HEADERS` (claims to be Chrome) | TimeoutError |
| no headers at all (aiohttp's own UA) | TimeoutError |
| `Accept` only, no UA override | TimeoutError |
| **one honest, self-identifying UA** | **HTTP 200, 812 KB, 0.7 s** |

Akamai here is not blocking the IP; it is **fingerprinting**. A client whose headers claim
to be Chrome while its TLS/HTTP2 handshake plainly is not gets tarpitted as a liar, and a
client that says what it actually is gets served at once. curl showed the same thing from
the other side: claiming Chrome failed in 0.26 s with an HTTP/2 framing error, while plain
`curl/8.x` fetched the page. So `collector.headers_for` now sends this estate an honest
`dealScout/1.0 (+…)` UA, and `parse_html_links` recovers 60 products from the category page.

Three things follow, and the third is the one worth remembering:

1. **The blanket browser-header policy was never universal.** It is right for every other
   source here — the comment on `BROWSER_HEADERS` documents shops that tarpit a bare UA —
   but stating it as a rule hid the one shop where it is exactly backwards. It is now a
   per-host policy with the measurement written next to it.
2. **Drop the query string.** The old watch URLs carried `?dcp=1&dppp=60&OrderBy=…`, and
   the shop's own robots.txt says `Disallow: *dppp` and `Disallow: *OrderBy*`. Python's
   `RobotFileParser` ignores a rule that does not begin with `/`, so nothing would have
   stopped us — which is precisely why it had to become a decision rather than stay an
   accident. The bare canonical URL returns the same catalogue and this engine sorts by
   its own judge anyway.
3. **"The parser is not the problem" was not true either.** That note pointed at a
   `var ecommerceData = {…}` block as though something read it. Nothing does, and nothing
   here has been added to: the block covers only the first **20** of the 60 products on the
   page, and a product page has to be fetched for per-size stock regardless — so a fifth
   listing reader would buy a partial signal for real complexity. Recorded rather than
   built. If it is ever wanted, `dimension5` joins to the `#colcode=` in each product URL,
   and that join was measured clean at 20/20.

The general lesson, which cost this project its best shop for months: **an inference about
a source has to be labelled as one.** "CI will be blocked too" reads exactly like the
measured half of the sentence it was attached to, and so was never retested.

**Its "was" prices are not RRPs, and this matters more than the fetching did.** Which?
analysed 160 Sports Direct products in 2025, found **58 whose reference price no retailer
anywhere was charging**, and reported the company to the CMA under the Consumer Protection
from Unfair Trading Regulations. The practice is visible in this shop's own football
listings: a `Predator Accuracy Injection+ Childrens Elite` in **EU 28.5** — a small child's
boot — carries a reference price of **€300**, which is the *adult* RRP for that boot. The
genuine junior RRP is about €130. The same shape appears across its junior range: `Pred Elt
Predator SG` at €264, `CopaP3Elt SG` at €252, `Predator Elite Juniors` at €260.

Two consequences; the first shaped the ranking until 2026-11-30:

1. **Every discount computed from this source is overstated.** A junior boot at €60 against
   a €300 "was" reports as 80% off; against its real €130 RRP it is 54% off. The judge
   ranks on that number, so this shop's finds will crowd out better ones from shops that
   publish an honest reference price — and `min_reference_price: 110`, which exists to
   prove a boot is a flagship, is trivially cleared by an inflated one. `pricehistory.py`
   already says the right thing about this — *"the retailer's RRP is its own claim; this is
   the one that can be checked"* — and its observed-price log is the answer here, since a
   claim this shop makes about the past can be replaced by what this tool watched it charge.
   **Wired 2026-11-30 (roadmap 0.4):** the hunt no longer ranks on a "was" price, and the
   emails quote it only as the shop's claim. A markdown counts only against the shop's
   printed 30-day low or this listing's own logged prices (`dealscout/discount.py`). The
   `min_reference_price` gate can still reject on a low "was", but a high one no longer
   clears it alone: without the catalogue's tier, the shop's 30-day low or a price this
   tool saw at that level, the RRP is flagged as the shop's claim.
2. **It defeats an inference that otherwise looks obvious.** Both brands' adult Elite ranges
   start at EU 35–36 (measured: 116 adult Nike Elites span EU 35–49, 84 adult adidas Elites
   span EU 36–48), so retailers shelve small sizes of the adult flagship under "Kids" — this
   shop lists `Kids' Superfly 10 Elite SG`, EU 36–39, at €317.99, which is a real adult RRP
   for a real adult boot. It is tempting to read an adult-band reference price as proof that
   a "Kids" label is about the shelf rather than the boot. It is not proof, because the same
   shop puts adult reference prices on genuine children's boots, and title plus price cannot
   tell the two apart. `tests/test_catalogue.py` records that reasoning against the day
   someone tries it again.

**komanda.lv** is the official adidas dealer for the Baltics and the only source with a
shop the boots can be tried on in. It sells at RRP, so `compare_at_price` is always null:
qualify it on absolute price, not on discount. A harness that demands a "was" price will
wrongly reject exactly the authorised dealers most worth trusting.

**futbola-apavi.lv** publishes no ld+json at all and renders its listing as bare image
anchors, so names come from the URL slug and price from markup. Its size picker is a set
of radio boxes and **only renders a size it can actually sell** — a boot down to its last
pair shows one box carrying `data-qty="1"`.

**voetbalshop.nl** is the widest catalogue outside Pro:Direct and the only *listing* here
that states per-size stock, which normally costs a request per product. Its swatch links
the sizes it can sell and prints the rest as plain text, so "is this option a link" is the
shop's own statement of stock rather than an inference about it. Measured 2026-08-26 on
`/en/football-boots.html`: 48 tiles, 34 with exact stock, and the 14 it declines to answer
for are **exactly** the 14 whose own `data-sizes` counter says every size is available —
where the markup draws no distinction and "all in stock" cannot be told from "no stock
rendered". Paging is ignored, as on teamsport.lv, so breadth comes from category URLs.
Its postage is the catch: **€24.99 to Latvia**, the dearest of any source here, so a find
must be about €25 better than a Baltic one to actually be a better buy.

**teamsport.lv states exact per-size stock — in US sizes, which had to be proven before it
could be read.** Its product pages carry a Magento swatch `jsonConfig` blob whose size
options each hold a `products` array: empty means that size is unavailable, non-empty means
it is buyable. That is complete per-size stock, and until 2026-08-27 the tool threw all of
it away — the generic variant reader rejects the labels because they are 5–12.5, a range
that is impossible in EU (EU starts at 35). So every run spent ~22 sequential product
fetches learning nothing.

The reason those numbers were not simply parsed: **5–12.5 is a valid UK *or* US ladder, and
UK and US differ by roughly a full size** — so reading the wrong one would tell the owner a
boot is in his son's size when it is not, the one mistake this engine must never make. The
system was settled with two independent lines of evidence, not plausibility:

1. **The shop states it.** Beside the swatch the page renders
   `<div class="size-additional-info">US izmēri</div>` — Latvian for "US sizes". (`UK`
   appears three times on the page but never near a size; `EUR` is the currency.)
2. **Nike's own ladder fits it exactly.** Nike's authoritative men's footwear chart
   (the `mens_footwear_us`/`size_eu` rows of `nike.com/size-fit/mens-footwear`) maps
   US 6.5→EU 39, 7→40, 8→41, 9→42.5 … 12→46. teamsport's in-stock sets on three probed
   boots (Vapor 16 Elite `FQ1457-446`, Phantom 6 High Elite `HJ2147-446`, Tiempo Maestro
   Elite `HQ3157-101`) are each a continuous slice of that ladder and nothing else — and
   the smallest rung teamsport lists, US 5, is EU 37.5, **exactly the owner's son's Nike
   size**, which is why its ladders bottom out there.

The conversion table (Nike US→EU, primary-sourced from Nike) lives in
`data/size_conversions.yaml`; `dealscout.sizeconvert` reads it and `variants.read_magento_swatch`
applies it. It is deliberately **not inferred**: a size is converted only when the page
names its system *and* the brand's ladder is recorded, and a US label the ladder cannot
place is dropped rather than mapped to a nearest EU size. teamsport is Nike-only in
practice, so only the Nike ladder is carried. Measured 2026-08-27: all three probed boots
now yield exact EU stock (1, 10 and 10 in-stock sizes respectively). If this reader ever
returns nothing where the swatch is clearly populated, check the `US izmēri` marker and the
Nike ladder's `last_verified` before the parser.

**futbolemotion.com** is the largest Spanish specialist and the best source of colourways
that never reach the Baltics. Its listing publishes ld+json for every product, so price
needs no scraping at all. Per-size stock is **not in the page**: the size table renders
`data-type="availability"` placeholders reading "Loading…" and is filled by a separate API
call, so every find here is capped at 🟡 *verify on click*. Two further traps, both nearly
recorded wrong. Its shipping to Latvia is quoted per order ("according to the order's
volume") and never published as a rate, so it deliberately carries **no `shipping:` figure**
— an invented number would silently reorder the shortlist. And it names no brand anywhere
a parser looks: not in the title ("F50 Elite FG L-Tech Football Boots") and not in the
structured data, while filing every boot under `/…/adidas/…`. Under `brands_only` that
read as an unknown brand and rejected the entire shop, so the brand is now recovered from
the retailer's own URL path. Like komanda.lv it publishes no "was" price — judge it on
absolute price, not on discount.

### Siblings — deliberately not monitored

`viskasfutbolui.lt` 🇱🇹 and `putsad.ee` 🇪🇪 are the *same operator, catalogue and prices*
as futbola-apavi.lv, on the same OpenCart theme; all three were checked on 2026-08-26 and
returned identical products at identical prices. They parse correctly, so they are here as
a fallback if the LV storefront goes away — but monitoring all three would triple the
request load for no extra coverage.

The same applies to **11teamsports' other locales** (`.pl`, `.nl`, `.at`): the same
Shopware platform and the same inventory as the `de-de` store already monitored, so they
would add requests without adding a single boot. Skipped for that reason, not a technical one.

---

## Tier 2 — stocks Elite, monitoring incomplete

Worth the work, not yet done. Listed so effort is spent where it pays. **Currently empty**
— as of 2026-08-26 every shop surveyed has either been wired into Tier 1 or has a recorded
reason below why it cannot be. New candidates land here after a qualifier run.

---

## Blocked — cannot be monitored from CI

| Source | Trust / note | Symptom |
|---|---|---|
| **unisportstore.com** 🇩🇰 | Unisport A/S, ~€155M revenue, top-3 European pure-play, €7 flat to LV. 3.7/5. **Now an R-GOL subsidiary.** | HTTP 405 on every request including the homepage — an IP-range block, not a page fault. Previously the best source of all (per-size stock *and* RRP), so the clean route is an **Awin / TradeDoubler affiliate feed**, which a human has to apply for. Not worth further scraping attempts. |
| **intersport.lv** 🇱🇻 | INTERSPORT BALTIJA, authorised Nike + adidas, Rīga mall stores | **Definitively dead as a source.** The site is a one-line page containing `<iframe src="http://www.intersport.com/">` — no catalogue, no API, nothing to read. Not "not yet probed"; there is nothing there. |
| **sportisimo.com** 🇨🇿 | 220+ stores, authorised — but **2.5/5, returns from abroad are the core complaint** | 403 on every category page |
| kickz.com 🇩🇪 | 3.7/5; subsidiary of 11teamsports, so the parent covers it | 403 (Cloudflare + PerimeterX) |
| keller-sports.com 🇩🇪 | 2.9–3.4/5, refund delays | no catalogue recovered |
| geomix.at 🇦🇹 | 2.1/5 and the site was unstable during research | connection failure |
| isport.ee 🇪🇪 | official adidas partner for Estonia since 2008 — clean, adidas-only | reachable, but no product links recoverable from the category page |



## Excluded by choice

- **zalando.lv** — does not carry the true Elite tier.
- **220.lv**, **kaup24.ee** — marketplace aggregators; also 403 on every category page.
- **decathlon.lv** — confirmed negative: Kipsta own-brand plus League/Club tiers only, no
  Nike at all on the Latvian site.
- **r-gol.com** 🇵🇱 — stocks Elite deeply (Superfly 11 Elite €292–305) and ships to LV for
  €5.99, free over €119, which made it look like the best find of the survey. But its
  Trustpilot is **1.6/5**, with orders cancelled after payment and delayed refunds as the
  dominant complaint. Not somewhere to send a €300 order. Its stock is also published
  per *physical shop* (`stationary_shop_id`), so online availability could not be read
  anyway — the size array on the page is a size *chart* with no availability, and reading
  it as stock would invent stock that isn't there.


---

## Adding a source

Run the qualifier before editing config; it answers all three questions at once and will
not be fooled by a shop that merely *looks* promising:

```
python -m dealscout.qualify www.example.com
```

Then add the listing URL to `watch:` in the hunt. Prefer, in order:

1. a Shopify `/collections/<name>/products.json?limit=250` endpoint,
2. a storefront's own GraphQL API (`catalogs:` in the hunt — see `magento.py`),
3. a page whose ld+json states per-size availability,
4. a rendered size picker (`<select>` or radio boxes),
5. rendered listing tiles (`parse_product_tiles`) — always name, link and price, and on a
   theme whose tiles carry a size swatch, exact per-size stock too (voetbalshop.nl),
6. a price with no sizes — still useful, but always 🟡 *verify on click*.

The tile reader is deliberately theme-agnostic. It finds tiles by class token *or* by the
catalogue data a theme hangs off them, keeps only the outermost match, and then reads each
tile strictly inside its own element. That last part is the whole safety of it: a listing
carries more tiles than products, because related-item carousels reuse identical markup,
and a reader that split the page on a marker string would pair a name with a neighbour's
price. Splitting on `product-item-info` does exactly that on voetbalshop, whose price sits
on the element *above* that div and whose size swatch sits *after* it. A wrong price is
worse than no price, so boundaries come from the parsed tree, never from a regex split.

**Printed 30-day lows (roadmap 1.4).** Wherever a page this tool reads prints the EU prior
price ("Zemākā cena pēdējo 30 dienu laikā", "Lowest price in the last 30 days", and ten other
languages), `collector/priorprice.py` keeps it, and the price log stores it. A low counts
only when it follows this product's own price in the same price block, and only in the
first price box that prints that price. A related product at the same price further down
does not lend this product its low when a link to its own page comes before its price, or
when it is printed outside that block. A struck-through or old-marked amount counts as the
box's own only when the marked element prints it itself and it is above the price. A line
of words alone (a VAT note) does not end the block. Three layouts remain blind spots. Two
can still lend another product's low. One is a same-priced product printed *above* the
price box. The other is a product printed inside the price block itself, close under this
product's price, when every amount it prints could be the box's own: this price with no
link before it, or only struck amounts above this price. The third, a link between two
printings of the price (a sticky bar above the box, an add-to-cart button before a "Total"
line), hides the box's low: no reading, never a wrong one.
Feeds carry no such field in the payloads read today (Shopify `products.json`, sportland's
GraphQL). So when a find from Pro:Direct, komanda.lv or sportland.lv claims a markdown and
no low has been read, the hunt reads that find's own page once, within the existing
confirmation budget (`scrape.max_confirmations`) and after every size and RRP confirmation.
A find the scout already read from its own page is not fetched again for it.
Which shops actually print one is not measured yet: this was built offline, and the hunt
log states it per enriched page ("30-day low …" or "not read").


### When a shop looks like it needs a browser

"It needs JavaScript" is usually a claim about *one* page, not the site. Before reaching
for a headless browser — which is slow, fragile and a new dependency in CI — try these,
in this order. teamsport.lv was written off here as Cloudflare-blocked and turned out to
need none of it:

1. **Read `robots.txt` for `Sitemap:` lines.** Sitemaps are static XML, served to anyone,
   and they list every product URL. sportland.lv gives 18,616 products this way; the
   default `/sitemap.xml` may be another storefront's, so take the URL robots names.
2. **Try the listing page, not the product page.** They fail independently. teamsport
   withholds the price on a *product* page and renders it on the *category* page.
3. **Identify the front end, then ask what it talks to.** A shell is not a dead end, it is
   a client — and the API it calls is usually open, because its own browser has no
   credentials either. sportland.lv loads `Scandiweb/pwa`; ScandiPWA is a React storefront
   *for Magento 2*, so its data comes from Magento's GraphQL at `/graphql`, which is
   public by design. (Magento's REST API at `/rest/V1/...` is not — teamsport returns 401
   — so the failure of one says nothing about the other.)
4. **Check whether an SPA embeds its state** (`__NUXT__`, `__NEXT_DATA__`, an inline JSON
   blob) before assuming it fetches everything.

Only when all four fail is a browser actually warranted. So far none of them has been.

voetbalshop.nl is the second case to prove it, and it failed step 3 outright: it is
Magento, but `/graphql` answers **403** from this network, so the route that unlocked
sportland.lv was simply not on offer. That says nothing about the site — its category
page renders all 48 tiles server-side, complete with a per-size swatch, and needed only a
reader that recognised a second theme's conventions. One dead route is not a dead shop.

**On GraphQL specifically:** introspection is the fastest way to learn a schema you have
no documentation for — `{__type(name:"ProductAttributeFilterInput"){inputFields{name}}}`
revealed that sportland accepts only `category_id`, `category_uid` and `url_key`, and no
free-text search, which is exactly why discovery has to come from the sitemap.

---

## 2026-09-13 — priorities after the Google review

**Owner feedback: Google Shopping has produced no valuable deals.** Weekly SerpApi
discovery is approved only as a low-priority, bounded experiment, not the primary source.
This is a code/documentation review, not a fresh retailer survey: the historical prices
above are not today's offers, and no paid searches or live stock checks were performed.

**Merchant-link limitation:** independent review found that `google_shopping.product_link`
normally points to `google.com/search` or `/shopping/product`, not a retailer.
The approved contract keeps/caches only genuine merchant links; Google-only hits are
discarded with diagnostic counts, not presented as actionable retailer leads.
No additional paid URL-resolution calls are approved. A response containing only Google
links therefore yields zero usable merchant leads, even if it contains many products.

### What to improve first

1. **Strengthen existing direct price/stock sources before buying more discovery.**
   Start with Pro:Direct Ireland and komanda.lv's already-supported Shopify JSON, then
   the existing size readers for 11teamsports, teamsport.lv, voetbalshop.nl and
   futbola-apavi.lv. Preserve polite request budgets and monitor reader failures.
   Validate the requested size's **own** price and availability together. *Done
   2026-11-30 (roadmap 0.5):* Shopify, schema.org pages with one Offer per size and
   variant rows that price each size now keep every size's own price beside its own
   stock, and a hunt reads the wanted size's. A shop that prints one price for the whole
   listing keeps it, and the email says it is not confirmed for the size.
   Use the catalogue's identity/tier and price history, not a retailer's claimed RRP,
   to avoid fictional discounts. Prioritize confirmed delivered cost to Latvia; an
   unknown shipping charge remains unknown. This builds on shipped readers, not a new
   integration or a promise that those shops currently have qualifying bargains.
2. **Keep useful price-only coverage, but label its limit.** SportsDirect is already
   an owner-used source; Sportland and FutbolEmotion also supply price leads.
   Without explicit requested-size availability these stay *verify on click*, never
   size-confirmed successes. Do not retry blocked retailers or duplicate locale feeds
   merely to raise candidate counts.
3. **Evaluate one authorized affiliate feed, only after access is established.**
   Pro:Direct is an existing lead in `VISION.md`; blocked Unisport is another lead,
   not a verified Awin/Tradedoubler entitlement. Confirm the specific programme,
   storefront/territory and permission for deal-comparison use before any integration.
   Awin is a plausible channel, but not anonymous free stock access:
   - Its [publisher FAQ](https://www.awin.com/gb/faqs) requires a one-off signup deposit,
     reimbursed only on reaching the first payment threshold. The public FAQ gives no
     fixed amount; confirm the amount at signup before spending. A low-volume personal
     project may never reach that threshold. Publisher verification and each
     advertiser's approval/terms are separate gates; acceptance is not assured.
   - [Feed access](https://help.awin.com/developers/docs/product-feed-list-download.md)
     covers joined advertisers and those explicitly allowing promotion before joining;
     the feed download key is separate from the Partner API key. No account/feed
     entitlement was verified here.
   - [Stock, size and delivery fields are optional](https://help.awin.com/developers/docs/hosting-feeds.md),
     and [feeds can omit products or become stale](https://help.awin.com/developers/docs/faqs-for-publishers.md).
     First request a small authorized sample with SKU/identity, size system, per-variant
     stock and price, currency, delivery coverage and update time. Reject it as a stock
     upgrade if these cannot be joined reliably. Feed format support is not a data
     completeness guarantee; image republication needs its own permission.

**Newsletters remain secondary sale signals.** The shipped parser extracts a brand-level
sale event, maximum advertised percentage and a link — not an exact product/size offer.
Use relevant existing subscriptions to cue a targeted direct check; never turn “up to
50% off” into a buy signal without current product evidence.

### Small outcome scorecard and stop rule

For the next four weekly discovery opportunities, review by **2026-10-11**, even if
refreshes are skipped or fail:

- Count **new, deduplicated, size-confirmed qualifying deals**, meeting the configured
  hunt with a genuine merchant link, correct boot identity/tier and current same-variant
  price/stock evidence. Separate discovery-exclusive merchant finds from deals already
  found by direct sources; discarded Google links never count as qualifying deals.
- Record owner-marked useful finds and wrong-size/stale-price false positives. Zero
  qualifying deals is a valid result; raw candidates and yield counts are diagnostics,
  not success. Keep errors distinct from genuinely empty results.
- Compare incremental useful finds with SerpApi attempts/credits and manual checking
  effort. Proposed minimum to continue: at least one discovery-exclusive, verified
  merchant deal the owner considers useful, within the approved budget and without
  additional paid link resolution.

At that review, recommend retiring paid weekly discovery if it adds no such outcome;
continuation needs an explicit value-based decision, not an automatically extended trial.
No broad source integrations, subscriptions or schedule changes are part of this review.
