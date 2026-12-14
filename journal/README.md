# dealScout market journal

Written by `python -m dealscout.run_journal` (`.github/workflows/journal.yml`) from the
price log in `prices/`. Public market data only: no household, person or size data.

- `rollups/YYYY-MM.jsonl`: per boot identity, per shop, per price basis, per month:
  count, min, median, max, first and last day, and the full histogram of daily prices.
  Kept forever. A month is never replaced by one built from less data.
- `weeks/YYYY-Www.json`: closed ISO weeks: markdown waves per shop and day, new lows
  per boot identity, in-size stock changes, first sightings of a generation. Written once.
- `lessons/YYYY-MM.md`: the monthly "what the market did" lesson, with its method and
  caveats. Written once.
- `state.json`: what the record covers, and which lessons were emailed.

Method: a price is the lowest price a listing (URL) showed that day (UTC), on one price
basis: `listing` (what the listing showed; for a shop that prices sizes separately, its
cheapest size) or `size` (the own price of a size a hunt asked for; which size is never
written). The two are never compared or pooled. Only direct reads count, so
Google-discovered sources are excluded. "Same" means within ±2%. The record is read from
this branch's git history, which still holds every observation ever pruned from `prices/`.
