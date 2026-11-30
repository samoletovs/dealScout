# Market knowledge

Sourced facts about how the market moves, read by the engine. They come from the market
research in `docs/market/` (2026-11-29), `SOURCES.md` and the example config.

| File | Read by | What it holds |
|---|---|---|
| `calendar.yaml` | `dealscout/salecalendar.py` | EU and Latvian sale windows and their typical depth. The shortlist email prints the next six weeks. |
| `channels.yaml` | `dealscout/channels.py` | Each channel's waterfall stage, whether it ships to Latvia, delivery and returns cost, customs zone, trust and how its data can be read. |
| `customs.yaml` | `dealscout/landedcost.py` | The amounts, dates and rates behind a delivered price from outside the EU. The conditions live in the code. |
| `brand_pages.yaml` | `dealscout/brandpages.py` | Each menswear brand's buying move, trap and red flag, its storefront and any sale or archive page the research recorded. The household bot offers the page when a member adds the brand. No entry is live-verified (`live_verified: false`): check a page with the bot's `/check` first. |

## Every entry carries its evidence

- **`source`**: an http(s) URL where the claim can be checked, or a list of them. The
  first one is shown to the reader. Where the research kept a primary link, that link is
  used. Otherwise the source is the playbook section that records the claim.
- **`evidence`**: the playbook's tag. `V` verified in a dated excerpt, `T` full text read,
  `P` official page excerpt, `S` secondary, `L` leak, `I` inference, `B` background
  knowledge not re-checked, `E` rule of thumb, `calc` arithmetic, `Own` dealScout's own
  data. Tags combine strongest first, e.g. `V/S`. An email link names the evidence
  ("inference", "leak") rather than saying "source" for everything.
- **`last_verified`**: the full date the claim was last checked against its source. It is
  not the date the file was edited.
- **`unknown`** is a value, not an omission. A missing delivery cost or duty rate is
  written as `unknown` and makes the delivered price unknown. It is never filled with a
  plausible number.

Research page fetches were blocked on 2026-11-29, so `V` there means a dated excerpt of
the linked page, not a full read.

## Refreshing

Facts rot at different speeds. Once an entry is older than its file's limit, the
shortlist email and the run's job summary name the file as due for re-verification, e.g.
"data/market/channels.yaml, last verified 2026-08-27". The data is still used meanwhile.
The tests never fail because a date passed: they check that every `last_verified` is
present, a full date and not in the future.

| File | Limit | Why |
|---|---|---|
| `calendar.yaml` | 120 days | Sale dates move every season; the research asks for a quarterly check. |
| `channels.yaml` | 183 days | Shops change slowly, but delivery fees move each season. |
| `customs.yaml` | 183 days | Several thresholds changed in 2026; re-check before relying on a quote. |
| `brand_pages.yaml` | 183 days | Sale and archive pages move between seasons. The bot names the research date when it offers a page; nothing reports this file as overdue yet. |

To refresh an entry, open its source, correct the fact and bump `last_verified`. Never
bump a date without re-checking. The first refresh is due by 2027-02-26, when the
boot-shop channels (checked 2026-08-27) reach 183 days; the warning starts the next day.
The calendar follows on 2027-03-29.

```
pytest tests/test_salecalendar.py tests/test_channels.py tests/test_landedcost.py tests/test_marketdata.py tests/test_brandpages.py
```

## Public data only

This repository is public. These files hold market facts. Nothing about a household
belongs here: no people, sizes, owned items, needs or purchases.
