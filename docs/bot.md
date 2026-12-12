# dealScout household bot

A private Telegram bot for the owner's household. The owner and his wife each keep their own
shopping profile in plain English, Latvian or Russian. Deals arrive as cards with
👍 / 👎 / ✅ Bought buttons. Email stays as the fallback.

The code lives in this public repository. **Household data never does.** It lives only in the
bot's Azure Table Storage, in the owner's own resource group.

```mermaid
flowchart LR
    subgraph Public["Public: this repo, GitHub Actions"]
      H[hunt.yml / shortlist.yml<br/>dealscout.run_hunt, run_shortlist]
    end
    subgraph Private["Private: owner's Azure resource group"]
      F[Function App<br/>bot/function_app.py]
      T[(Table Storage<br/>profiles, cards, ledger)]
    end
    TG[Telegram]
    H -- "POST /api/engine/cards<br/>(public deals only)" --> F
    F -- "GET /api/engine/feedback<br/>(URL + 👍/👎 only)" --> H
    F <--> T
    TG <-- "webhook + secret token" --> F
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
- [For the wardrobe run (S3b)](#for-the-wardrobe-run-s3b)

## What it does

| | |
|---|---|
| **Profiles** | Each member keeps their own favourite brands, an avoid list, sizes per clothing category, a needs list (item, size, max price, deadline) and watched sale or archive pages. |
| **Languages** | Plain English, Latvian and Russian, plus slash commands. Fixed rules, no AI model: an edit is either understood exactly or not saved, and every reply states what changed. |
| **Access** | Only members can use it. With no admins configured, nobody gets in. Admins come from app settings and invite others with a one-time link. |
| **Cards** | Boots hunt and shortlist finds arrive as cards. 👍 / 👎 / ✅ Bought go into a private ledger. |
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
four tables, Log Analytics and Application Insights. The storage account refuses shared keys:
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

```bash
(cd bot && func azure functionapp publish "$APP" --python --build remote)
```

If this fails with `403` right after the first deploy, wait 2–5 minutes for the role assignments
to propagate and run it again.

### 6. Register the webhook

The local tool reads a git-ignored `bot/.env`. Write it from the variables, then register:

```bash
python3 -m venv .venv && . .venv/bin/activate && pip install -q -r requirements.txt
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
Push-Location bot; func azure functionapp publish $APP --python --build remote; Pop-Location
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
| Show profile | `profile` | `profils` | `профиль` |
| Pause cards | `pause` / `resume` | `pauze` / `turpini` | `пауза` / `продолжай` |
| Language | `english` | `latviski` | `по-русски` |
| Delete my data | `forget me` | `aizmirsti mani` | `забудь меня` |

Commands: `/profile` `/brands` `/avoid` `/sizes` `/size <category> <size|clear>` `/needs`
`/needs add item; size; max price; deadline` `/needs remove N` `/pages` `/pages add URL [note]`
`/pages remove N` `/why` `/bought` `/pause` `/resume` `/mute [feed]` `/unmute feed`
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
  suggests `watch <link>`.
- **Brands:** favourites and avoid are mutually exclusive. Liking an avoided brand moves it, and
  the reply says so. Plain language splits on `and` / `un` / `и`; `/brands add` splits only on
  commas, so `Marks and Spencer` stays one brand.

Today the bot posts the boots hunt and shortlist. Brands, sizes, needs and pages are stored now
for the private wardrobe run, which is added next ([S3b](#for-the-wardrobe-run-s3b)).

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

One exception: a hunt that sights a **new boot generation** always emails that alert. The cards
carry finds only, so when the bot takes the finds, the email holds the alert alone; a run whose
only news is the sighting emails it without posting to the bot. A failed alert email fails the
run, and the sighting is raised again next time.

## Privacy

1. **Where household data lives.** Members' ids, sizes, brands, avoid lists, needs, watched
   pages, feedback and purchases exist only in the bot's Table Storage. They are never in this
   repository, its Actions logs, its artifacts or the `price-history` branch.
2. **Engine → bot:** only public market data (deals from hunts already in the public config).
3. **Bot → engine:** only `{at, url, verdict, feed}` for 👍/👎 on engine cards. No member
   ids, no purchases, nothing from private wardrobe cards.
4. **Logs** are structured events (action, counts, error type). They contain no ids, text, URLs
   or tokens. A test runs a whole household journey and fails if any household value reaches a
   log record. The Azure SDK and aiohttp loggers are held at WARNING because they log URLs.
   The engine's logs in public Actions runs name no URL, token or payload.
5. **No transcripts.** Only the parsed fields are stored.
6. **`/profile`** shows everything stored about you. **`/forget`** (with a confirm button)
   deletes your profile, sent cards, ratings and purchases; your access stays. **`/revoke`**
   (admin) removes a member's access and deletes their data.
7. **Secrets** are set out of band and never committed. The webhook and the engine API compare
   them in constant time and refuse everything when unset or shorter than 32 characters.
8. **Watched pages are public websites only.** A page must be `http(s)`, with no login in the
   URL and the default port. Its host must be a public DNS name: no IP address, no `localhost`,
   `.local`, `.internal` or similar, and every address it resolves to must be public.
   Metadata addresses such as `169.254.169.254` are refused. This stops a chat message from
   pointing the server at private networks.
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

| GitHub secret | Purpose |
|---|---|
| `DEALSCOUT_BOT_URL` | The `engineApiUrl` output. |
| `DEALSCOUT_BOT_ENGINE_TOKEN` | Same value as `DEALBOT_ENGINE_TOKEN`. **Not** the Telegram token. |

Unset GitHub secrets mean email only, exactly as before the bot existed.

## Day two: redeploy, rotate, remove, local mode

- **Redeploy infrastructure:** run `az deployment group create -g dealscout-bot-rg -f infrastructure/main.bicep`
  **without** `appExists=false`. The template reads the live app settings and merges its own
  over them, so your secrets survive.
- **Redeploy code:** `(cd bot && func azure functionapp publish "$APP" --python --build remote)`.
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
- **Tests:** `pytest -q` at the repository root covers the bot offline. The Table Storage
  contract also runs against the [Azurite](https://learn.microsoft.com/azure/storage/common/storage-use-azurite)
  emulator when one listens on `127.0.0.1:10002` (`npx azurite-table`), and is skipped otherwise.

## For the wardrobe run (S3b)

The next session adds the private wardrobe run inside the bot. These are the plug-in points:

- **Storage:**
  - Call `dealbot.repos.register_member_table("dealbot…")` for any new table partitioned by
    chat id (page state, private price memory). `/forget` and `/revoke` then delete it too.
  - Private price memory stays in the bot's tables, never on the public `price-history` branch.
- **Inputs:** `Store.profiles()` yields `(chat_id, Profile)` with `brands`, `avoid`, `sizes`,
  `needs` and `pages` for every member.
- **Output:** `CardSender(store, telegram).deliver(Batch(feed="wardrobe", feed_label=…, kind="private", cards=…), recipients=[chat_id], origin="private")`.
  Private cards get the same buttons, dedupe and ledger, and are never returned by the feedback
  API. `cards.parse_batch(payload, kinds=("private",))` validates a payload built as JSON.
- **Fetching watched pages (DNS rebinding):** `urlguard.validate_page_url` runs when a page is
  *added*. DNS can change after that, so at every fetch the run must:
  1. call `urlguard.resolve_public(host)` again and connect only to an address it returned;
  2. re-check every redirect hop with `check_public_url` and `resolve_public`.
- **Trigger:** add a timer function next to the HTTP routes in `bot/function_app.py`.
- **Packaging:** the Functions app root is `bot/`.
  - To import the engine (`dealscout/`, `data/`), add a publish step that copies them into the
    package.
  - Add their runtime requirements (`pyyaml`, `beautifulsoup4`, `requests`, `markdown`) to
    `bot/requirements.txt`.
