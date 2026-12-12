# dealScout — agent instructions

Personal bargain-hunting wardrobe assistant. A **co-pilot, not an autopilot**: detect an unmissable deal → notify → the human approves and checks out.

## Diagram maintenance

Update the [solution flow](README.md#what-it-does) in the same PR when a depicted
trigger, decision, handoff, store or outcome changes. Check its source links and
preview the diagram. An internal refactor that changes neither needs no redraw.

## Golden rules (never break)

1. **No unattended auto-buy.** EU Strong Customer Authentication (PSD2) requires a human to approve every card payment > €30. dealScout only *detects and notifies*.
2. **No payment credentials in the repo, ever.** No card data, no secrets committed.
3. **Never hardcode a user.** Brands, sizes, targets, contacts live in per-user config (`config.*.yaml`), not in code. The engine must stay user-agnostic so family/friends can be added by config alone.
4. **Prefer affiliate feeds over scraping.** Scrape only the owner's own watch-list pages, at a polite rate; respect robots/ToS and the EU database right.
5. **Quality bar is a hard filter.** Big logos/wordmarks/monograms are rejected; enforce the natural-fibre threshold; treat visible branding as a negative signal.

## Architecture

- `dealscout/config.py` — load per-user YAML config.
- `dealscout/models.py` — `WatchItem`, `Product`, `Verdict` dataclasses.
- `dealscout/collector.py` — turn a watch item into a `Product` snapshot (stub → implement via ld+json / feeds).
- `dealscout/judge.py` — the deal judge (pure, well-tested): price vs target + quality/logo/fabric rules. **This is the heart.**
- `dealscout/hunt.py` — the *hunt* judge: evaluates a declarative `Hunt` (tier/soleplate/size/brand/price) three-state, so an unstated attribute is *unknown* rather than failed. Also validates a hunt's `require:` against the values the engine can actually assign, so stale config fails loudly.
- `dealscout/catalogue.py` + `data/<category>.yaml` — the tier catalogue. Reads a title against a brand's real ladder and returns `adult-flagship` / `junior-flagship` / `takedown` / `unknown`, plus model line, generation and whether that generation is current. Replaces `"elite" in title`, which called a €70 Diadora *Academy* boot a flagship and a €130 junior Elite the same thing as a €280 adult one. It **classifies, never filters** — the owner buys for a child, so a junior flagship is a legitimate find; the job is to make sure he can tell which he is being offered. Consulted *before* the vocabulary, because `extract_attrs` matches in declaration order and `elite` shadows `academy` permanently. `data/*.yaml` carries `last_verified`: generation status is a season snapshot and rots silently. It also reads two things a retailer's spelling would otherwise hide: `title_rewrites` repairs how a shop writes a name (SportsDirect truncates "Copa Pure 3 Elite" to `CopaP3Elt`, and spells grounds out in words so Nike's `SG-Pro` *soleplate* strands a bare "Pro" that demotes a flagship), and `legacy_numbered` reads adidas's retired `.1`/`.2`/`.3`/`.4` tiers — `.1` is a flagship, level with `+`, and `.2`/`.3`/`.4` are Pro/League/Club. That numbering is read from the **raw** title because the dot is the whole signal: normalised, `Copa Pure 3` (a current generation) and `.3` (a League takedown) are the same characters. `junior_false_friends` removes names that merely contain a junior marker ("Vini Jr", "Kids of Immigrants") before the markers are read, and the vocabulary's `fit: junior` must survive without them too. `rrp_inference_blockers` stops an indoor, turf or explicitly adult boot from being called junior on price alone.
- `dealscout/notify.py` — buy-signals report (markdown) + email via the shared `courier` service (ACS).
- `dealscout/newsletters.py` — parse brand newsletters → SaleEvents, judge by tier + discount (P3 signal source). Each event carries its sale *phase* (`sale_phase` → `SaleEvent.phase`/`phase_evidence`): early (member pre-sale, early access), main ("up to X% off" alone), late ("extra X% off sale", "already reduced": a second markdown) or unknown. The subject decides first, then the body, ignoring footer, navigation and sign-up boilerplate; discount depth never decides the phase. The digest prints the phase with the words that set it. Patterns are English-only and not yet calibrated on real newsletters.
- `dealscout/senders.py` — summarize inbox senders (subscription-health signal).
- `dealscout/inbox.py` — read recent newsletters from the dedicated mailbox via IMAP (App Password; Gmail by default, any IMAP server works). Folders are found by their RFC 6154 special-use flags, never by Gmail's English paths: `\All` + `\Junk` where the server has an all-mail folder, otherwise INBOX + `\Archive` + `\Junk`, with the usual archive and junk names as a fallback. `[Gmail]/All Mail` does not exist on other servers or on a Gmail account in another language, where the scan used to see 0 newsletters.
- `dealscout/digest.py` — compose the periodic 🟢/🟡 digest.
- `dealscout/feedback.py` — 👍/👎 act-on loop: emit rating links in emails, read replies back from the inbox (the mailbox is the ledger), tally them. A 👎 on a surfaced deal is a golden-set candidate.
- `dealscout/monitor.py` — the seen-products ledger: classifies a sighting as new / price-drop / back-in-stock / seen, so a cron reports news rather than repeating itself.
- `dealscout/successors.py` — the successor watch. A current generation in `data/football_boots.yaml` can name its `expected_successor` (confirmed / rumoured / inferred, with a source), entered as an `upcoming` generation so the classifier reads it like any other boot. The first time any tracked shop lists one, the hunt raises **one** alert that the predecessor will now clear, then words the predecessor as superseded in later reports and says why. The data file is never rewritten by a sighting. Memory is `successors.json` on the public `price-history` branch (`DEALSCOUT_SUCCESSORS_PATH`): the hunt writes it, and the shortlist only reads it to word rows the same way. A sighting is recorded only once its email is delivered, and it stores market facts only, never a size.
- `dealscout/pricehistory.py` — price memory: an append-only log of one observation per product per run, read back as an honest `PriceMemory` ("cheapest seen in 45 days" / "not enough history yet"). The retailer's RRP is its own claim; this is the one that can be checked.
- `dealscout/discount.py` — honest discounts. Keeps three price questions apart: the legal discount against the shop's printed 30-day low (`Product.prior_price`, read by `collector/priorprice.py`), observed value against this listing's own logged prices (`PriceMemory.listing`, like with like via `size_priced`), and affordability (the hunt's absolute bands, judged in `hunt.py`). The shop's "was" price is only ever its claim: never ranked on, never turned into a percentage, and not enough on its own to clear `min_reference_price`. Golden cases pin `expected.discount` (genuine / fake / unverified / none).
- `dealscout/collector/priorprice.py` — the prior-price reader (roadmap 1.4). It finds, in a page's visible text, the 30-day low an EU shop must print beside a reduction, in twelve languages. It reads product pages fetched by `collect`/`enrich` and each listing tile on its own. A shortlisted feed or tile find that claims a markdown with no low gets its own page read once, within the hunt's confirmation budget. A find read from its own page (`Product.from_page`) is not fetched again. Only an explicit window (30 days, or Latvia's 7) sets L (`benchmark: lowest-prior`). A median or lowest-ever price is recorded as what it is and is never used as L. A low counts only when it follows this product's own price in the same price block, in the first price box that prints that price; SOURCES.md names the layouts where a neighbour can still lend its low. `PriorPrice.for_price` records which price it followed, so a size priced on its own is never measured against another price's low. The price log stores it on the observation (`prior_price` / `prior_benchmark` / `prior_days`, written only when printed), never with a size.
- `dealscout/marketlog.py` — the price log as market data: harvests every observation from the `price-history` branch's git history (nothing pruned from the working tree is lost), reduces it to one daily minimum per listing per price basis (direct reads only; a size's own price never pools with a listing price), and keeps durable monthly rollups per identity per shop per basis with full price histograms.
- `dealscout/journal.py` — the market journal (roadmap 2.1): weekly markdown waves, new lows, in-size stock changes and generation first sightings, sale-window comparisons (Black Friday vs earlier lows), and the monthly "what the market did" lesson with its method and caveats.
- `dealscout/ladder.py` — the price ladder (roadmap 2.2), pure: p10/p25/p50 of daily prices per brand × tier × generation status × audience → can't-miss / good / normal, each rung citing its evidence, or "not enough data". One price basis per ladder (listing prices by default); the household budget still decides.
- `dealscout/recommend.py` — the buy/wait/watch recommender (roadmap 2.4), pure and explainable: BUY, WAIT (until an event, with the price to act at) or WATCH (alert at €X), with every reason citing its evidence and a confidence (high / medium / low / none = "not enough data"). It reads the ladder placement on the price's own basis (a size's own price falls back to listing prices only when own-size prices are too few, and says so), the household budget, a seen successor and the superseded ladder, the next sale window that reaches the shop's market, stock depth in the wanted size, the honest discount, price memory, delivered cost and an optional deadline. Rules seeded from roadmap §3.1 and the boots chapter: the can't-miss or good rung is a buy even with Black Friday ahead; a seen successor means wait while the price sits above the superseded ladder's good rung; a listing that has held one price for weeks is not waited on, and a scarce wanted size turns an acceptable price into a buy; a deadline overrides waiting (then the other rules decide: it never makes a dear price a buy until the last two weeks, and a passed deadline decides nothing); the household ceiling still decides. A class whose usual price sits above its tier's whole RRP band holds mis-keyed boots and reads as not enough data. An alert price is only ever a ladder rung or the household's own threshold, never computed from a percentage.
- `dealscout/ask.py` — `python -m dealscout.ask <url> [--size S] [--data PATH] [--json] [--deadline D] [--budget EUR]` (roadmap 2.5) and the stable API behind it (below). It reads one public product page with the hunts' own collectors in one fetch, loads the public market data from a local `price-history` checkout (price log; the journal's rollups, or the log itself when the journal has written none; `successors.json`), and answers with the recommender. Its `advise()` / `Advisor` give the hunt and shortlist emails one 🧭 verdict line per row; an advice failure never stops an email.
- `dealscout/run_journal.py` — journal entrypoint (`journal.yml`, weekly + monthly): harvest → rollups, weeks, lessons on the `price-history` branch → email the newest closed month's lesson once.
- `dealscout/run.py` — watch-list entrypoint: load → collect → judge → notify.
- `dealscout/run_digest.py` — digest entrypoint: read inbox → parse → judge → email digest.
- `dealscout/serpsearch.py` — cache-only Google Shopping result mapping and filters; `serpapi.enabled` is the shared off switch.
- `dealscout/discovery.py` — the only paid-search client: weekly refresh, account reserve, renewal-bound attempt budget, locked atomic state and cache-only reads.
- `dealscout/run_serpapi.py` — weekly discovery refresh → judge (fibre off, fabric verified on click) → notify; `--no-email` for explicit verification.
- `dealscout/eval.py` — golden-set scorer (drift scorecard). Cases in `evals/golden.yaml` are scored by the wardrobe judge, or — when they name a `hunt:` — by `judge_hunt`. `expected.attrs` pins the attributes behind a verdict so a case cannot pass for the wrong reason. A hunt case with a `market:` block (the day, its ladders, a seen successor, sale windows in the calendar's own shape, a deadline) can pin `expected.recommendation`: the buy/wait/watch action and exactly the reasons that decided it. Run `python -m dealscout.eval`.
- `dealscout/marketdata.py` — the shared rule for `data/market/*.yaml`: every entry needs an http(s) `source`, an evidence tag and a full-day `last_verified`. An entry missing one is rejected. One checked longer ago than its file's limit is still used, but `overdue()` names the file as due for re-verification in the shortlist email and the job summary; the tests check only that each date is present, well-formed and not in the future.
- `dealscout/salecalendar.py` + `data/market/calendar.yaml` — EU and Latvian sale windows with typical depth and a source each (France's soldes and Black Friday computed by rule; Latvia's dates a labelled working assumption). The shortlist prints the next 6 weeks, each line linking its source.
- `dealscout/channels.py` + `data/market/channels.yaml` — the channel map: waterfall stage, ships to Latvia, delivery and returns cost, customs zone, trust and data access per channel. The shortlist uses it only to tell a shop outside the EU from one inside it.
- `dealscout/landedcost.py` + `data/market/customs.yaml` — pure delivered cost to Latvia with customs: the €3 flat duty only for ≤ €150 via IOSS or post (1 Jul 2026 – 1 Jul 2028), the normal tariff otherwise, €2 EU fee per line from 1 Nov 2026, 21% VAT. Returns its assumptions, and "unknown" for an unknown import route. Rank finds by `LandedCost.rank_key` (the shortlist does, via `shortlist.rank_key`): a find whose delivered price is unknown sorts below every find with one, as with "was" prices: an unknown cost never makes a row look cheaper.

## The `ask` API (for the household bot)

`dealscout.ask.ask(url, size=None, data=Path("price-history"), today=None, *, deadline=None, budget=None, category="football_boots") -> AskResult`, or `await ask_async(...)` inside an event loop.

- `data` is a loaded `Market` (`Market.load(path)`, reusable and read-only) or the path of a `price-history` checkout. Without one the answer still comes, with "not enough data" where the market would have spoken.
- `size` is the EU size wanted ("37.5", "37 1/3"). It decides which price and stock are read and is **never logged, written or echoed**: the result says whether "your size" is in stock and how many sizes are left, never which.
- `deadline` (a date) and `budget` (the most the person pays, in euros) are the person's own; nothing about them is stored.
- `ask` only reads. It never appends to the price log and never records a successor sighting.
- Only http(s) URLs on a public host are read. Redirects are followed by hand and every hop is checked the same way, and connections go through a resolver that refuses a non-public address (which also defeats DNS rebinding). The bot adds its own guard on top.
- It never raises for a page it cannot answer. `AskResult.ok` is False with `error` one of `invalid-url`, `not-public`, `bad-size`, `robots`, `fetch-failed`, `no-product`, and a `message`.

`AskResult.to_dict()` (`to_json()`) is the stable shape, `schema: 1`. Add fields freely; renaming or removing one needs `schema: 2`.

| Key | What it holds |
|---|---|
| `url`, `ok`, `error`, `message`, `asked_on` | the request and its outcome |
| `listing` | title, brand, shop, url, price, currency, `price_basis` (`size` = the asked size's own price, `listing` = the page's), `claimed_was` (the shop's claim), `prior_low` + `prior_label` (its printed 30-day low), `delivered` (a phrase) + `delivered_total` |
| `identity` | category, `boot_key` (no size in it), name, tier, line, generation, generation_status, generation_year |
| `stock` | `asked`, `in_stock` (the asked size: true / false / null = not published), `sizes_in_stock`, `sizes_listed`, `scarce` |
| `memory` | this boot's price memory across shops, with `listing` for this page alone |
| `ladder` | class, rung, placement, basis, price_basis, reason (when not enough data), rungs with evidence |
| `successor` | a seen successor: name, replaces, seen, evidence, source; or null |
| `calendar` | sale windows ahead that reach the shop's market: id, name, market, when, start, end, depth, depth_pct, evidence, source |
| `recommendation` | `action` (buy / wait / watch), `headline`, `line`, `confidence`, `until`, `until_date`, `alert_at`, `decided_by`, `reasons` (each: code, says, confidence, evidence, source, leans) |
| `data` | which market data the answer rests on: root, observations, first/last day, ladder source and months, successors seen, note |

Reason codes: `stock`, `deadline`, `successor`, `superseded`, `generation`, `ladder`, `budget`, `memory`, `next-sale`, `sale-now`, `black-friday`, `held-price`, `prior-price`, `discount`, `delivered`. The first `decided_by` reasons decided the action; golden cases pin exactly those (`expected.recommendation`).

## Where the owner's real profile lives

The design brief and the filled personal profile (sizes, preferences, budget bands, brand shortlist) live in the owner's **private vault** (mindVault), not in this repo. This repo carries only the schema (`config.example.yaml`) and the engine.

Household members' chat-managed profiles (brands, sizes, needs, watched pages), ratings and purchases live only in the private household Telegram bot's Azure storage. The bot's code is in `bot/` and `infrastructure/`; the engine reaches it only through `dealscout/botclient.py` (see [`docs/bot.md`](docs/bot.md)).

## Conventions

- Python 3.11+, type hints everywhere, `logging` not `print`, async for I/O, dataclasses for structured data.
- Tests: `pytest` (AAA, one behaviour per test, mock external calls).
- Golden path: GitHub Actions cron for v1; Azure Functions + Cosmos later. Managed identity, no API keys.

## Paid discovery contract

- Only the weekly discovery workflow receives `SERPAPI_KEY`; hunt and shortlist
  must never issue search requests, even if a local caller supplies a key.
- `serpapi.enabled` applies to all consumers. Keep direct stock checks independent.
- Budget attempts before dispatch, never log keys/query text/response bodies, and
  surface quota/network failures separately from successful empty results.
- Reuse the `price-history` branch and common workflow concurrency group for
  discovery state. Never silently recreate a missing checkout or corrupt ledger.
- Cache is for discovery links; use current retailer evidence for prices/stock.
  Do not append cached Shopping prices to the historical price log.
