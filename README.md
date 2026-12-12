# dealScout

> Personal bargain-hunting wardrobe assistant. Watches a curated list of quality menswear, judges when a price is *genuinely* unmissable, and emails a buy-signal — you approve and check out yourself.

**Status:** 🚧 scaffold (v1 in progress) · **Type:** personal tool, multi-user-ready · part of [NauroLabs](https://naurolabs.com)

## What it does

dealScout is a **co-pilot, not an autopilot**:

1. **Watches** product pages / feeds for the items on your list.
2. **Judges** each price against your targets **and** your quality / logo / fabric rules — surfacing only the *"can't-say-no"* deals.
3. **Notifies** you by email + a buy-signals report you review in VS Code; **you** complete checkout (EU Strong Customer Authentication requires a human anyway).

It never buys unattended and never stores card details.

```mermaid
flowchart TD
    Watch["Watch list and buying rules"] --> Collect["Read watched products"]
    Collect --> Judge["Judge the price and quality of each product"]
    Judge --> Report["Write the buy-signals report, even if empty"]
    Report -->|At least one signal| Email["Email the shortlist"]
    Email --> Human{"Worth buying?"}
    Human -->|Yes| Checkout["You check out with the retailer"]
    Human -->|No| Dismiss["Dismiss"]
```

Follow the [watch-list run](dealscout/run.py) and the [deal judge](dealscout/judge.py).

## Architecture

- **Engine** (this repo) — shared logic; knows nothing about any specific user.
- **Config** (per-user) — sizes, targets, watch-list, quality rules. Lives **outside** the repo (owner's private vault); [`config.example.yaml`](config.example.yaml) shows the shape. Copy it to `config.local.yaml` (git-ignored).
- **Personal-first, multi-user-ready:** adding a person = adding a config, not changing code.

## Quick start

Ensure all dependencies are installed by running `pip install -r requirements.txt` before executing tests.

```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt
cp config.example.yaml config.local.yaml           # then edit your watch-list
python -m dealscout.run
pytest -q
```

## Configuration

See [`config.example.yaml`](config.example.yaml) — encodes target sizes, fit-by-context, the logo rule, natural-fibre threshold, per-category "can't-say-no" prices, the brand shortlist, and the watch-list. Email is configured via env (see [`.env.example`](.env.example)); never commit real addresses or secrets.

## Ask about one product

Paste a link and get buy now, wait, or watch, with the evidence behind it:

```bash
# The public market data, once (refresh with: git -C ../price-history pull):
git fetch origin price-history && git worktree add ../price-history price-history
python -m dealscout.ask https://shop.example/boot --size 42 --data ../price-history
python -m dealscout.ask https://shop.example/boot --size 42 --data ../price-history \
    --deadline 2027-03-01 --json
```

It reads the page, places the boot in the catalogue and on the price ladder built from
our own price log, checks the sale calendar and the successor watch, and prints every
reason with its source and how sure it is. Unknown stays "not enough data". The size you
give is never logged or stored. The hunt and shortlist emails carry the same verdict, one
🧭 line per row.

## Sources

See [`SOURCES.md`](SOURCES.md) — which retailers are monitored, which cannot be, and the
evidence for each. A source qualifies only if it is reachable, stocks the tier being
hunted, and publishes readable per-size stock. Check a candidate before adding it:

```bash
python -m dealscout.qualify www.example.com /collections/boots-sale
```

### Google is weekly discovery, not the stock monitor

Google Shopping has not produced useful deals for the owner so far. It is a
low-priority experiment, not the primary source. Direct retailer checks still
run twice daily; the shortlist remains weekly and available on demand.

Only [`serpapi.yml`](.github/workflows/serpapi.yml) receives `SERPAPI_KEY`. Each
Saturday it refreshes the general Shopping queries and enabled hunt queries,
deduplicated across both sets. With the current two six-query sets this requests
48-60 searches in a four/five-week month, rather than roughly 570.

- `serpapi.enabled: false` disables discovery everywhere, including hunts and
  shortlists; direct sources continue.
- `cycle_budget: 60` caps attempted searches by the **provider's renewal date**,
  including failures that may already have cost a credit.
- `account_reserve: 50` stops this project before it spends the shared account's
  last 50 credits. Other applications must enforce their own budgets; this is
  not a distributed lock on their requests.
- `max_searches_per_refresh: 12` bounds even a manually triggered refresh.
- The free Account API is checked before spending and after each search. Quota
  exhaustion produces an explicit **Paused** status; network/API failures
  produce **Failed** and a nonzero job exit, not "nothing on sale."
- Cached links expire after eight days. Hunts/shortlists fetch live retailer
  evidence from at most `scrape.link_budget` cached links per hunt: yesterday's
  Google price or stock is never treated as today's observation.
- Google-only search/product links are discarded, not mistaken for merchant
  pages or resolved with more paid requests. Only canonical direct merchant
  links are retained; query text and tracking/token parameters are not stored.
  A successful query with no usable merchant links is still billable.

Discovery cache and attempt reservations live at
`price-history/discovery/state.json` on the existing `price-history` data branch.
All three workflows serialize data writers and save reservations even after a
failed refresh. Missing checkout/corrupt state fails closed. Do not delete/reset
that state to recover quota; wait for the account's renewal. A forced termination
before the data-branch push can still lose that run's unpublished reservations;
the account reserve is checked independently on the next run.

Normal runs and `scan()` are cache-only even if a local key is present. To refresh
intentionally without email:

```bash
python -m dealscout.run_serpapi --no-email
```

The job summary and `out/discovery-status.md` distinguish cached, disabled,
paused and failed discovery. Cached-only reruns do not resend Shopping emails.
See [the source priorities](SOURCES.md) for the non-Google direction.

## Roadmap

- **v1 (now):** cron → page-watch/feeds → deal judge → email + report. Detect-and-notify only.
- **Later:** affiliate feeds (Awin) to cut scraping · Telegram notifications · Cosmos-backed multi-user config · a small web onboarding page for family/friends.

## Guardrails

- **No unattended auto-buy** — SCA + ToS + fraud risk.
- **No payment credentials** in this repo, ever.
- **Prefer feeds over scraping**; scrape only your own watch-list pages, politely.
- **Never hardcode a user** — brands, sizes, contacts live in config, not code.
