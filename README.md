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
flowchart LR
    C[Per-user config<br/>sizes · targets · rules] --> COL[Collector<br/>feeds / page-watch]
    COL --> J[Deal judge<br/>price vs target + quality/logo/fabric]
    J -->|unmissable only| N[Notify<br/>email + buy-signals report]
    N --> H{You approve?}
    H -->|yes| CO[Checkout + SCA<br/>done by you]
    H -->|no| X[Dismiss]
```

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

## Sources

See [`SOURCES.md`](SOURCES.md) — which retailers are monitored, which cannot be, and the
evidence for each. A source qualifies only if it is reachable, stocks the tier being
hunted, and publishes readable per-size stock. Check a candidate before adding it:

```bash
python -m dealscout.qualify www.example.com /collections/boots-sale
```

### Google discovery is retired

Paid Google Shopping discovery (SerpApi) was **retired on 2026-11-30** by the owner's
decision: it was not bringing value. Its nine weekly refreshes, from 3 October to
28 November 2026, made 108 paid searches. They returned 3,928 results and **0**
merchant links. Google answers with its own search and product pages, which this tool
discards rather than paying again to resolve them. The review is recorded in
[`SOURCES.md`](SOURCES.md) ("2026-11-30 — Google discovery retired").

- `serpapi.enabled: false` in the config switches discovery off for every consumer.
  Hunts and shortlists read no discovery cache. Direct retailer checks are unaffected:
  hunts still run twice daily, and the shortlist runs weekly and on demand.
- [`serpapi.yml`](.github/workflows/serpapi.yml) has no schedule. A manual run with
  discovery off makes no paid request and fails, so it cannot pass for a quiet week.
- The code (`discovery.py`, `serpsearch.py`, `run_serpapi.py`) stays, dormant and
  tested, so the decision can be reversed. A revival needs a new owner decision
  recorded in `SOURCES.md`, `serpapi.enabled: true`, the `SERPAPI_KEY` secret and the
  schedule restored. Until the merchant-link problem is solved it would still find
  nothing. Its budget rules are in [`AGENTS.md`](AGENTS.md) ("Paid discovery
  contract"); the full operating notes it ran under came with
  [#84](https://github.com/samoletovs/dealScout/pull/84) and remain in this file's history.
- The last discovery state stays at `price-history/discovery/state.json` on the
  `price-history` data branch, as evidence.

### The newsletter digest is paused

[`digest.yml`](.github/workflows/digest.yml) runs only when started by hand. No
newsletter mailbox is configured, and brand favourites are moving to a household chat
bot. Without the `DEALSCOUT_IMAP_*` secrets the digest now fails instead of reporting
success after reading nothing. Restore its schedule once a mailbox is configured.

## Roadmap

- **v1 (now):** cron → page-watch/feeds → deal judge → email + report. Detect-and-notify only.
- **Later:** affiliate feeds (Awin) to cut scraping · Telegram notifications · Cosmos-backed multi-user config · a small web onboarding page for family/friends.

## Guardrails

- **No unattended auto-buy** — SCA + ToS + fraud risk.
- **No payment credentials** in this repo, ever.
- **Prefer feeds over scraping**; scrape only your own watch-list pages, politely.
- **Never hardcode a user** — brands, sizes, contacts live in config, not code.
