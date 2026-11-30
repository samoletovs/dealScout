# dealScout household bot

A private Telegram bot for the owner's household. The owner and his wife each keep their own
shopping profile in plain English, Latvian or Russian. Deals arrive as cards with
👍 / 👎 / ✅ Bought buttons. Email stays as the fallback.

Two kinds of cards arrive: the public engine's boots hunt and shortlist, and each member's own
**wardrobe** cards, which the bot finds once a day on the sale and archive pages that member
watches ([the wardrobe run](#the-wardrobe-run)).

The code lives in this public repository. **Household data never does.** It lives only in the
bot's Azure Table Storage, in the owner's own resource group.

```mermaid
flowchart LR
    subgraph Public["Public: this repo, GitHub Actions"]
      H[hunt.yml / shortlist.yml<br/>dealscout.run_hunt, run_shortlist]
    end
    subgraph Private["Private: owner's Azure resource group"]
      F[Function App<br/>bot/function_app.py<br/>+ daily wardrobe timer]
      T[(Table Storage<br/>profiles, cards, ledger,<br/>page state, price memory)]
    end
    TG[Telegram]
    W[Watched sale pages<br/>public shop websites]
    H -- "POST /api/engine/cards<br/>(public deals only)" --> F
    F -- "GET /api/engine/feedback<br/>(URL + 👍/👎 only)" --> H
    F <--> T
    TG <-- "webhook + secret token" --> F
    F -- "daily GET: robots.txt honoured,<br/>DNS re-checked on every hop" --> W
    H -. "email, only if the bot<br/>could not deliver" .-> E[courier email]
```

- [What it does](#what-it-does)
- [Owner setup, step by step](#owner-setup-step-by-step)
- [Talking to it](#talking-to-it)
- [Cards, feedback and the email fallback](#cards-feedback-and-the-email-fallback)
- [Privacy](#privacy)
- [Engine API (v1)](#engine-api-v1)
- [Settings](#settings)
- [Day two: redeploy, rotate, remove, local mode](#day-two-redeploy-rotate-remove-local-mode)
- [The wardrobe run](#the-wardrobe-run)

## What it does

| | |
|---|---|
| **Profiles** | Each member keeps their own favourite brands, an avoid list, sizes per clothing category, a needs list (item, size, max price, deadline) and watched sale or archive pages. |
| **Languages** | Plain English, Latvian and Russian, plus slash commands. Fixed rules, no AI model: an edit is either understood exactly or not saved, and every reply states what changed. |
| **Access** | Only members can use it. With no admins configured, nobody gets in. Admins come from app settings and invite others with a one-time link. |
| **Cards** | Boots hunt and shortlist finds arrive as cards. 👍 / 👎 / ✅ Bought go into a private ledger. |
| **Wardrobe** | Once a day the bot reads each member's watched pages and sends that member cards for their sizes and needs: favourite brands rank higher, avoided brands and big logos never appear, and the household's fibre rule applies. Adding a brand offers its known sale page; `/check <link>` says whether a page can be read. |
| **Learning** | A 👎 from anyone in the household keeps that boot out of later runs. Purchases stay inside the bot. |
| **Forgetting** | `/profile` shows everything stored about you; `/forget` deletes it. |

## Owner setup, step by step

About 20 minutes. You need:

- an Azure subscription;
- the [Azure CLI](https://learn.microsoft.com/cli/azure/install-azure-cli) (`az`);
- [Azure Functions Core Tools v4](https://learn.microsoft.com/azure/azure-functions/functions-run-local) (`func`);
- Python 3.11+ and the [GitHub CLI](https://cli.github.com/) (`gh`);
- a clone of this repository.

The commands are bash (Linux, macOS, WSL, Git Bash, Codespaces). PowerShell equivalents for the
variable steps follow step 8.

> **Two different tokens.** The **Telegram bot token** from BotFather lives *only* in the
> Function's app settings (and in a local `bot/.env` if you use local mode). It never goes into
> GitHub. GitHub gets a separate **engine token** (`DEALSCOUT_BOT_ENGINE_TOKEN`), which can only
> post deal cards and read 👍/👎.

### 1. Create the bot in BotFather

In Telegram, open [@BotFather](https://t.me/BotFather):

1. Send `/newbot`.
2. **Display name:** `dealScout` (suggested; `/setname` changes it later).
3. **Username:** your choice, ending in `bot` (e.g. `yourname_dealscout_bot`). It cannot be
   changed later: a new username means a new bot and a new token.
4. Copy the **token** (`123456789:AA…`). Treat it like a password.
5. Send `/setjoingroups`, pick the bot, choose **Disable**. The bot works only in private chats.

### 2. Deploy the Azure resources

```bash
az login
az group create -n dealscout-bot-rg -l northeurope
az deployment group create -g dealscout-bot-rg -f infrastructure/main.bicep -p appExists=false
```

`appExists=false` is for this first deploy only (see [redeploy](#day-two-redeploy-rotate-remove-local-mode)).
Read the outputs back into shell variables:

```bash
out() { az deployment group show -g dealscout-bot-rg -n main --query "properties.outputs.$1.value" -o tsv; }
APP=$(out functionAppName); WEBHOOK_URL=$(out webhookUrl); ENGINE_URL=$(out engineApiUrl)
echo "$APP"; echo "$WEBHOOK_URL"; echo "$ENGINE_URL"
```

This creates one Function App (Python 3.11, Flex Consumption), a storage account with the bot's
six tables, Log Analytics and Application Insights. The storage account refuses shared keys:
the app reaches it through its managed identity.

### 3. Generate the two shared secrets

```bash
read -rsp "Paste the BotFather token: " BOT_TOKEN; echo
WEBHOOK_SECRET=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
ENGINE_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")
```

`read -s` keeps the token out of your shell history.

### 4. Set the app settings

Replace `@your_telegram_username` with your Telegram @username. If you have none, put your
numeric Telegram id: message the bot once and it replies with your number. An admin @handle is
pinned to the first chat that uses it, so a later owner of that username never becomes admin;
a numeric id (shown by `/users`) is the firmest entry once you know it.

```bash
az functionapp config appsettings set -g dealscout-bot-rg -n "$APP" --output none --settings \
  TELEGRAM_BOT_TOKEN="$BOT_TOKEN" \
  DEALBOT_WEBHOOK_SECRET="$WEBHOOK_SECRET" \
  DEALBOT_ENGINE_TOKEN="$ENGINE_TOKEN" \
  DEALBOT_ADMINS="@your_telegram_username"
```

`--output none` matters: without it `az` prints every setting, secrets included.

### 5. Publish the code

The Functions app is `bot/` plus the engine it imports for the wardrobe run (`dealscout/`,
`data/` and `config.example.yaml`). `manage.py package` stages exactly those into
`build/dealbot-app/` (git-ignored); publish from there:

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -q -r requirements.txt
python bot/manage.py package
(cd build/dealbot-app && func azure functionapp publish "$APP" --python --build remote)
```

The staging copies an allowlist, so a local `bot/.env` or SQLite file can never be shipped.
Publishing `bot/` on its own is no longer enough: the app imports the engine at start-up.

If this fails with `403` right after the first deploy, wait 2–5 minutes for the role assignments
to propagate and run it again.

### 6. Register the webhook

The local tool reads a git-ignored `bot/.env`. Write it from the variables, then register (in the
virtual environment from step 5):

```bash
umask 077
cat > bot/.env <<EOF
TELEGRAM_BOT_TOKEN=$BOT_TOKEN
DEALBOT_WEBHOOK_SECRET=$WEBHOOK_SECRET
DEALBOT_ENGINE_TOKEN=$ENGINE_TOKEN
DEALBOT_ADMINS=@your_telegram_username
DEALSCOUT_BOT_URL=$ENGINE_URL
DEALSCOUT_BOT_ENGINE_TOKEN=$ENGINE_TOKEN
EOF
python bot/manage.py webhook "$WEBHOOK_URL"
python bot/manage.py doctor
```

`webhook` also installs the command menus in English, Latvian and Russian. It refuses to
register without a webhook secret of at least 32 characters. `doctor` should print `ok` on every
line, including `engine API answered: 200`.

### 7. Give the public engine its two secrets

```bash
gh secret set DEALSCOUT_BOT_URL -R samoletovs/dealScout --body "$ENGINE_URL"
printf '%s' "$ENGINE_TOKEN" | gh secret set DEALSCOUT_BOT_ENGINE_TOKEN -R samoletovs/dealScout
```

Again: this is the engine token, not the BotFather token.

### 8. Start, invite, verify

1. Open your bot in Telegram and press **Start**. It greets you in your Telegram language.
2. Send `/invite`. Forward the one-time link to your wife. When she taps it and presses
   **Start**, she is a member with her own profile, in her Telegram language (`/language`
   switches). The link works once and expires after 48 hours. `/invite @her_username` works
   too.
3. Send `/users`: both of you are listed, by Telegram id.
4. In GitHub, run **Actions → dealScout shortlist → Run workflow**. The shortlist always reports,
   so cards arrive. The log reads `household bot: N card(s) posted — delivered`, and no email is
   sent.
5. Tap 👍 or 👎 on a card. The next run logs `household bot: 1 rating(s) read`.
6. **Wardrobe.** Set a size (`knitwear size M`), add a favourite brand (`add A.P.C.`: the bot
   offers its Surplus page; tap 👀 Watch) and `/check` that page. The wardrobe timer runs daily
   at 05:15 UTC. To run it now: Azure portal → the Function App → Functions →
   `wardrobe_timer` → **Test/Run** → Run. Cards arrive under "🧥 Wardrobe — your watched pages";
   a page that cannot be read gets one message saying why. Application Insights logs one
   `wardrobe_run` event with counts only.

If you won't use local mode, you may delete `bot/.env` now: the values live in Azure and GitHub.

**PowerShell 7 equivalents for steps 2–7:**

```powershell
$out = az deployment group show -g dealscout-bot-rg -n main --query properties.outputs | ConvertFrom-Json
$APP = $out.functionAppName.value; $WEBHOOK_URL = $out.webhookUrl.value; $ENGINE_URL = $out.engineApiUrl.value
$BOT_TOKEN = Read-Host "Paste the BotFather token" -MaskInput
$WEBHOOK_SECRET = python -c "import secrets; print(secrets.token_urlsafe(32))"
$ENGINE_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
az functionapp config appsettings set -g dealscout-bot-rg -n $APP --output none --settings `
  "TELEGRAM_BOT_TOKEN=$BOT_TOKEN" "DEALBOT_WEBHOOK_SECRET=$WEBHOOK_SECRET" `
  "DEALBOT_ENGINE_TOKEN=$ENGINE_TOKEN" "DEALBOT_ADMINS=@your_telegram_username"
python -m venv .venv; .venv\Scripts\Activate.ps1; pip install -q -r requirements.txt
python bot/manage.py package
Push-Location build/dealbot-app; func azure functionapp publish $APP --python --build remote; Pop-Location
@"
TELEGRAM_BOT_TOKEN=$BOT_TOKEN
DEALBOT_WEBHOOK_SECRET=$WEBHOOK_SECRET
DEALBOT_ENGINE_TOKEN=$ENGINE_TOKEN
DEALBOT_ADMINS=@your_telegram_username
DEALSCOUT_BOT_URL=$ENGINE_URL
DEALSCOUT_BOT_ENGINE_TOKEN=$ENGINE_TOKEN
"@ | Set-Content -Encoding utf8 bot/.env
python bot/manage.py webhook $WEBHOOK_URL
python bot/manage.py doctor
gh secret set DEALSCOUT_BOT_URL -R samoletovs/dealScout --body $ENGINE_URL
$ENGINE_TOKEN | gh secret set DEALSCOUT_BOT_ENGINE_TOKEN -R samoletovs/dealScout
```

## Talking to it

Write normally; slash commands do the same things exactly. Edits always change **your own**
profile.

| | English | Latviešu | Русский |
|---|---|---|---|
| Add favourites | `add Sunspel, Asket` · `I like COS` | `pievieno Sunspel, Asket` · `man patīk COS` | `добавь Sunspel, Asket` · `мне нравится COS` |
| Avoid | `avoid Zara` · `I don't like Zara` | `izvairies no Zara` · `nepatīk Zara` | `избегай Zara` · `не нравится Zara` |
| Stop avoiding | `stop avoiding Zara` | `vairs neizvairies no Zara` | `больше не избегай Zara` |
| Remove | `remove COS` | `noņem COS` | `убери COS` |
| Size | `shoe size 42` · `dress size 38` | `apavu izmērs 42` · `kleitas izmērs 38` | `размер обуви 42` · `размер платья 38` |
| Clear a size | `remove shoe size` | `dzēs apavu izmēru` | `удали размер обуви` |
| Need | `need wool jumper, size M, under €80, by 15 Dec` | `vajag vilnas džemperi, izmērs M, līdz 80 €, līdz 15.12.` | `нужен шерстяной свитер, размер M, до 80 €, к 15 декабря` |
| Done with a need | `remove need 1` | `izsvītro 1` | `вычеркни 1` |
| Watch a page | `watch https://…` | `seko https://…` | `следи за https://…` |
| Stop watching | `unwatch 1` | `noņem lapu 1` | `убери страницу 1` |
| Can you read a page? | `check https://…` | `pārbaudi https://…` | `проверь https://…` |
| Show profile | `profile` | `profils` | `профиль` |
| Pause cards | `pause` / `resume` | `pauze` / `turpini` | `пауза` / `продолжай` |
| Language | `english` | `latviski` | `по-русски` |
| Delete my data | `forget me` | `aizmirsti mani` | `забудь меня` |

Commands: `/profile` `/brands` `/avoid` `/sizes` `/size <category> <size|clear>` `/needs`
`/needs add item; size; max price; deadline` `/needs remove N` `/pages` `/pages add URL [note]`
`/pages remove N` `/check URL` `/why` `/bought` `/pause` `/resume` `/mute [feed]` `/unmute feed`
`/language en|lv|ru` `/forget` `/help`. Admins also have `/invite`, `/invite @name|id`, `/invite cancel` (cancels unused invite
links), `/users`, `/revoke id` (removes a member and their data) and `/revoke @name` (cancels a
pending invite; members are kept by number, not by name). A revoke also cancels every unused
invite link, because a link is not tied to a person and could otherwise let the removed member
straight back in; the reply says so, and `/invite` makes a new one.

How it reads you:

- **Size categories** are the engine's (`tee`, `shirt_casual`, `shirt_formal`, `knitwear`,
  `jacket`, `trousers`, `outerwear`, `shoes`, `accessory`) plus `dress`, `skirt` and `top`
  (blouse), each with English, Latvian and Russian names. Sizes are kept as written: `42`,
  `42,5`, `EU50`, `M-L`, `37⅓`, `37 1/3`, `W32 L34`.
- **Needs:** size, max price and deadline are optional. A size may come before its word, as
  Latvian and Russian put it (`42. izmērā`, `42 размера`). A part that isn't clearly one of them
  stays in the item text (`jumper by Christmas`) rather than being guessed. So does a choice of
  sizes (`size M or L`, `50, 52`): the bot won't pick one for you. A bare `10.5` is
  never read as a date; `līdz` / `до` mean a deadline before a date and a price before an amount.
- **Pages:** only public websites (see [Privacy](#privacy)). A bare link is not saved; the bot
  suggests `watch <link>`. `/pages` shows each page's last read: when, how many products, or
  why it could not be read.
- **Checking a page:** `/check <link>` reads the page live, as the wardrobe run would, and replies
  "readable" (how it was read, how many products with prices, sizes and fabric stated) or "not
  readable" and why (robots.txt, no products with prices, prices not in euros, not found…).
- **Brands:** favourites and avoid are mutually exclusive. Liking an avoided brand moves it, and
  the reply says so. Plain language splits on `and` / `un` / `и`; `/brands add` splits only on
  commas, so `Marks and Spencer` stays one brand. Adding a brand the market research covers
  offers its sale or archive page with a 👀 Watch button, its buying move and any red flag
  (Ted Baker not shipping to Latvia, Luca Faloni never on sale). Those pages come from
  `data/market/brand_pages.yaml` and have not been opened live: `/check` one first.

Brands, sizes, needs and pages drive the private [wardrobe run](#the-wardrobe-run).

## Cards, feedback and the email fallback

```
🟢 Buy now · 🆕 New
adidas Predator Elite FG
💶 €55 · shop's "was" €130 (its claim)
🚚 €62 with delivery · Pro:Direct (IE)
📏 EU 37⅓ in stock
• adult flagship · 2025
• cheapest seen in 45 days
https://…
[👍] [👎] [✅ Bought]
```

- The shop's "was" price is shown only as the shop's own claim, and the bot derives no
  percentage from it. Discount and price-memory lines are the engine's own wording, from the
  same helpers as the email.
- From a shop outside the EU, the delivered price includes duty, the EU fee and VAT, as in the
  email. When part of it is not known, the card says so (`delivered price unknown`,
  `≈€125 + clearance fee`) with the working, and never shows the known part as the price.
- A wardrobe card looks the same, with the shop's own size labels (`📏 M in stock`) and its
  reasons as notes: your need, the fabric (`🧶 100% merino` or "fabric not stated — check it on
  the page"), the delivered price or why it is unknown, a real markdown against what this page
  was seen charging you, "cheapest seen in 12 days" or "not enough price history yet", and a
  favourite brand. See [the wardrobe run](#the-wardrobe-run).
- Each run posts one header per feed (`🔕 Mute this feed` button), then the cards. A
  shortlist always posts its header, even when every item is already in the chat or the list is
  empty, so asking for it never meets silence.
- **Not repeated:** the same card at the same price within 14 days (6 for the weekly shortlist).
  A new price or back-in-stock is always news.
- **Never again:** a product anyone in the household 👎'd or bought.
- **Paused or muted** members are skipped.
- Taps go into the private ledger; the latest tap wins and the button shows `✓`. `/bought` lists
  your purchases; `/why` explains the last card.

**Email is the fallback.** The hunt and the shortlist post to the bot first. They email only
when the bot is **unavailable**:

- the two secrets are not set;
- the bot is unreachable or answers with an error;
- it has no members yet;
- a card send failed.

When the bot was reached and stayed quiet on purpose (paused, muted, already sent, 👎/bought),
the run is **handled**: no email, and the run succeeds. A run fails only when the bot was
unavailable **and** the email failed too. `--no-email` (or the shortlist's `email: false`) sends
nothing anywhere.

## Privacy

1. **Where household data lives.** Members' ids, sizes, brands, avoid lists, needs, watched
   pages, each page's last read, the prices seen on those pages, feedback and purchases exist
   only in the bot's Table Storage, partitioned by member. They are never in this repository,
   its Actions logs, its artifacts or the `price-history` branch: the wardrobe's price memory
   is private and per member, and never joins the public price log.
2. **Engine → bot:** only public market data (deals from hunts already in the public config).
3. **Bot → engine:** only `{at, url, verdict, feed}` for 👍/👎 on engine cards. No member
   ids, no purchases, nothing from private wardrobe cards.
4. **Logs** are structured events (action, counts, error type). They contain no ids, text, URLs
   or tokens. Two tests run whole household journeys (chat, cards, a wardrobe run, `/check`, a
   purchase) and fail if any household value reaches a log record: ids, brands, sizes, needs,
   watched URLs, product names, prices. The Azure SDK and aiohttp loggers are held at WARNING because they log URLs.
   The engine's logs in public Actions runs name no URL, token or payload.
5. **No transcripts.** Only the parsed fields are stored.
6. **`/profile`** shows everything stored about you, including how many prices the wardrobe
   remembers for you. **`/forget`** (with a confirm button) deletes your profile, sent cards,
   ratings, purchases, page states and remembered prices; your access stays. **`/revoke`**
   (admin) removes a member's access and deletes their data.
7. **Secrets** are set out of band and never committed. The webhook and the engine API compare
   them in constant time and refuse everything when unset or shorter than 32 characters.
8. **Watched pages are public websites only.** A page must be `http(s)`, with no login in the
   URL and the default port. Its host must be a public DNS name: no IP address, no `localhost`,
   `.local`, `.internal` or similar, and every address it resolves to must be public.
   Metadata addresses such as `169.254.169.254` are refused. This stops a chat message from
   pointing the server at private networks.
   Names can be re-pointed after a page is added (DNS rebinding), so every fetch checks again:
   the host is resolved, every address must be public, and the connection is pinned to those
   addresses (the HTTP client cannot look the name up itself). Redirects are never followed
   automatically: each hop is checked, resolved and pinned the same way, at most five. No proxy
   from the environment is used. A body is read only up to 5 MB.
10. **Courtesy.** The wardrobe run honours each site's robots.txt (RFC 9309; an unreadable one
    means "not today"), waits at least 2 seconds between requests to one host (longer when
    robots.txt asks), reads each watched page once per day however many members watch it, and
    sends the engine's User-Agent (`dealscout/collector/http.py`).
9. **Membership** is by Telegram id, never by name. Invite links are stored only as a hash.

## Engine API (v1)

Base URL: the deployment output `engineApiUrl` (`https://<app>…/api/engine`), stored as the
GitHub secret `DEALSCOUT_BOT_URL`. Every call needs `Authorization: Bearer <DEALBOT_ENGINE_TOKEN>`.

| Status | Meaning |
|---|---|
| `200` | done |
| `400` | invalid JSON or payload (the error names the field, never echoes it) |
| `401` | missing or wrong token |
| `413` | body over 256 KB |
| `503` | engine token, Telegram token or storage not configured |

**`POST /cards`**:

```json
{
  "version": 1,
  "feed": "boots-junior",
  "feed_label": "Football boots — Elite, EU 37/37.5, under €100",
  "kind": "hunt",
  "summary": "3 new or changed",
  "cards": [{
    "url": "https://…", "title": "adidas Predator Elite FG",
    "price": 55.0, "currency": "EUR", "was": 130.0,
    "band": "must-buy", "change": "new", "previous_price": null,
    "shop": "Pro:Direct (IE)", "landed": 62.0,
    "sizes": ["37.33"], "size_confirmed": true,
    "notes": ["adult flagship · 2025", "cheapest seen in 45 days"]
  }]
}
```

Field rules:

- `feed`: `[a-z0-9-]`, at most 40 characters;
- `kind`: `hunt` or `shortlist`;
- `cards`: 1–25 (0–25 for a shortlist, whose header reports even an empty list);
- `url`: http(s), at most 1000 characters;
- `title`: at most 200 characters;
- `band`: `must-buy`, `good` or empty;
- `change`: `new`, `price-drop`, `back-in-stock` or empty;
- `notes`: at most 6, each at most 200 characters.

Unknown fields are ignored. The response counts what happened:

```json
{"version": 1, "accepted": 1, "members": 2, "recipients": 2, "sent": 2,
 "duplicates": 0, "suppressed": 0, "paused": 0, "muted": 0, "failed": 0}
```

The engine reads the counts as:

- `members == 0` → unavailable;
- `failed > 0` → unavailable;
- `sent > 0` → delivered;
- anything else → handled.

**`GET /feedback?since=<ISO-8601>`** (default and maximum: the last 180 and 400 days):

```json
{"version": 1, "now": "2026-11-30T09:00:00Z", "truncated": false,
 "events": [{"at": "2026-11-30T08:12:03Z", "url": "https://…", "verdict": "down", "feed": "boots-junior"}]}
```

One event per member and engine card, carrying that member's current 👍/👎. Purchases and private
cards are never included. The engine treats a URL as rejected when any event says `down`.

## Settings

| Function app setting | Purpose |
|---|---|
| `TELEGRAM_BOT_TOKEN` | From BotFather. Only here (and local `bot/.env`). |
| `DEALBOT_WEBHOOK_SECRET` | ≥ 32 characters; Telegram echoes it on every webhook call. |
| `DEALBOT_ENGINE_TOKEN` | ≥ 32 characters; the engine API bearer token. |
| `DEALBOT_ADMINS` | Chat ids or @handles, comma-separated. Empty = nobody can use the bot. |
| `DEALBOT_LANG` | Language for people whose Telegram language isn't en/lv/ru (default `en`). |
| `DEALBOT_TABLE_URL` | Set by Bicep: Table Storage via managed identity. |
| `DEALBOT_TABLE_CONNECTION`, `DEALBOT_DB` | Local only: Azurite connection string / SQLite path. |
| `DEALBOT_ENGINE_CONFIG` | Optional: the engine config whose `filters` and `deal` bands the wardrobe uses. Default: the `config.example.yaml` packaged with the engine. |

| GitHub secret | Purpose |
|---|---|
| `DEALSCOUT_BOT_URL` | The `engineApiUrl` output. |
| `DEALSCOUT_BOT_ENGINE_TOKEN` | Same value as `DEALBOT_ENGINE_TOKEN`. **Not** the Telegram token. |

Unset GitHub secrets mean email only, exactly as before the bot existed.

## Day two: redeploy, rotate, remove, local mode

- **Redeploy infrastructure:** run `az deployment group create -g dealscout-bot-rg -f infrastructure/main.bicep`
  **without** `appExists=false`. The template reads the live app settings and merges its own
  over them, so your secrets survive.
- **Redeploy code:** `python bot/manage.py package`, then
  `(cd build/dealbot-app && func azure functionapp publish "$APP" --python --build remote)`.
- **Rotate the engine token:**
  1. Generate a new one.
  2. Set `DEALBOT_ENGINE_TOKEN` (step 4).
  3. Set the GitHub secret again (step 7).
- **Rotate the webhook secret:**
  1. Set `DEALBOT_WEBHOOK_SECRET`.
  2. Update `bot/.env`.
  3. Run `python bot/manage.py webhook "$WEBHOOK_URL"` again.
- **Rotate the bot token:** `/revoke` in BotFather, then update `TELEGRAM_BOT_TOKEN` and re-run
  `webhook`.
- **Remove everything:**
  1. `az group delete -n dealscout-bot-rg`, which deletes all household data;
  2. `gh secret delete DEALSCOUT_BOT_URL -R samoletovs/dealScout`;
  3. the same for `DEALSCOUT_BOT_ENGINE_TOKEN`;
  4. `/deletebot` in BotFather.

  The engine falls back to email.
- **Local mode** (no Azure; SQLite in `bot/data/`, git-ignored):
  `python bot/manage.py poll`. It refuses to take over a registered webhook unless given
  `--force`, because that would silence the deployed bot; re-run `webhook` afterwards. Add
  `--serve 8080` to also serve the engine API on `127.0.0.1:8080`. To post real cards to it:
  `DEALSCOUT_BOT_URL=http://127.0.0.1:8080/api/engine DEALSCOUT_BOT_ENGINE_TOKEN=<token> python -m dealscout.run_shortlist`.
- **Wardrobe now, locally:** `python bot/manage.py wardrobe` runs the wardrobe once against the
  configured storage and Telegram, and prints counts only.
- **Tests:** `pytest -q` at the repository root covers the bot offline, the wardrobe run over a
  fake web included. The Table Storage
  contract also runs against the [Azurite](https://learn.microsoft.com/azure/storage/common/storage-use-azurite)
  emulator when one listens on `127.0.0.1:10002` (`npx azurite-table`), and is skipped otherwise.

## The wardrobe run

Once a day (05:15 UTC, the `wardrobe_timer` function) the bot reads every member's watched
pages and sends each member their own wardrobe cards. `/check <link>` runs the same reading
on one page, live, from the chat.

```mermaid
flowchart LR
    P[Store.profiles<br/>brands · avoid · sizes · needs · pages] --> R[read each page once<br/>pagefetch.GuardedFetcher]
    R --> A[dealscout.apparel<br/>garments: category, sizes, fabric, logos]
    A --> J[dealscout.wardrobe.judge<br/>per member]
    M[(dealbotprices<br/>private price memory)] --> J
    C[channel map + landedcost.quote] --> J
    J --> S[CardSender<br/>feed wardrobe · kind private]
    R -. "cannot read" .-> N[one message to the page's owner, with the reason]
```

**Reading a page.** Each distinct page is read once per run, however many members watch it,
longest-waiting first; a run that reaches its request budget (400) or 12 minutes leaves the
rest for the next day. A Shopify collection (`…/collections/<name>`) is read through its
`products.json`, in the currency its own page states (only when that is the shop's own
currency: Shopify converts prices per market). Anything else goes through the engine's readers:
schema.org ld+json, product tiles, or a single product page. A page that only renders products
with JavaScript has nothing to read, and `/check` says so. A few kept garments whose fabric or
size the listing did not state are read from their own page (4 per page, 24 per run).

**Judging, per member** (`dealscout/wardrobe.py`):

| Rule | What it does |
|---|---|
| Avoided brand | never shown |
| Big logo, wordmark, monogram | rejected (`filters.reject_big_wordmarks`) |
| Fabric | a stated composition below `filters.natural_fibre_min` (70%) is rejected; an unstated one is shown as "fabric not stated — check it on the page", never rejected silently. Read in English, Latvian, Russian, German, French and Italian, main fabric only (`dealscout/composition.py`). |
| Size | the member's size for the garment's category, or a need's size. Stated sizes must include it in stock; unstated sizes are verified on click. |
| Price, menswear | the config's bands (`deal.must_buy` / `good_offer` / `never_above`) |
| Price, dresses, skirts, tops | no bands: shown only for a matching need, under its max price |
| Needs | a need in the same category raises the card, more as its deadline nears. Its category is the one the engine gives a garment of that name (`need hoodie` is knitwear); a need that names no garment is saved with a warning that the wardrobe cannot match it. Its max price is checked against the delivered price of the size the member would buy, when that is known. |
| Favourite brands | rank higher |
| Unknowns | an unverified fabric or size is never 🟢 Buy now |

The score uses the markdown an honest benchmark shows (`dealscout/discount.py`): the shop's
"was" price is shown as its claim and never ranked on.

**Delivered price and order.** The channel map (`data/market/channels.yaml`) gives a shop's
customs zone and delivery; `landedcost.quote` turns that into a delivered price. A shop the map
does not know has an unknown delivered price ("this shop is not in the channel map"). Cards are
ordered by `LandedCost.rank_key` first, so a card whose delivered price is unknown never ranks
above one whose price is known; the judge's score orders each group. At most 10 cards per
member per run.

**Private price memory.** One price a day per garment in the member's size, kept 180 days in
`dealbotprices`, partitioned by member. A size's own price and the listing's price (its
cheapest size, when the shop did not say which) are kept apart and never compared, and a size
the page simply did not state is never read as "out of stock", so "🔄 Back in stock" means it
was seen sold out. It gives "cheapest seen in N days" (or "not enough price
history yet") and "−20% vs its usual €62 here". `/forget` deletes it with the rest.

**When a page cannot be read**, its owner gets one message with the reason (robots.txt
disallows it, the page is gone, no products with prices, prices not in euros, the site did not
answer…). A reason that may pass by itself (no answer, a server error, rate limiting) is
reported when the page fails on two runs in a row, whatever the reasons; a lasting one at once.
That is one message per run of failures, unless a different lasting reason appears. When a
reported page reads again, its owner is told. `/pages` always shows each page's last read.

**Brand sale pages.** `data/market/brand_pages.yaml` holds each researched brand's buying move,
trap, red flag, storefront and any sale or archive page the research recorded. Adding a brand
offers its page with a 👀 Watch button. No entry has been opened live (`live_verified: false`):
the research host could not reach the brands' sites.

**Code.** `bot/dealbot/wardroberun.py` (the run and `/check`), `bot/dealbot/pagefetch.py`
(guarded fetching and robots.txt); in the engine, user-agnostic: `dealscout/apparel.py`,
`dealscout/composition.py`, `dealscout/wardrobe.py`, `dealscout/brandpages.py`.
