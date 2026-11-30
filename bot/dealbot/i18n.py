"""Every sentence the bot says, in English, Latvian and Russian.

``tests/bot/test_bot_i18n.py`` checks that all three languages have the same keys and the same
``{placeholders}``, so a reply can never crash or fall silent in one language only.
"""

from __future__ import annotations

from .settings import LANGUAGES

_EN: dict[str, str] = {
    "welcome": (
        "👋 Hi! I'm dealScout's household assistant — an automated bot, not a person. I post "
        "deals as cards with 👍 / 👎 / ✅ Bought buttons, and I keep your favourite brands, "
        "sizes, needs and the pages you want watched.\n"
        "Try: add Sunspel, Asket · shoe size 42 · need wool jumper, size M, under €80\n"
        "/help lists everything. /profile shows what I store; /forget deletes it."
    ),
    "welcome_back": "👋 Welcome back. /help lists what I can do.",
    "stranger": (
        "This is a private household bot. If someone invited you, send them this number: "
        "{chat_id}"
    ),
    "stranger_bad_link": (
        "That invite link has expired or was already used — ask for a new one. "
        "Your number: {chat_id}"
    ),
    "help": (
        "I keep your shopping profile and post deals as cards.\n\n"
        "Brands\n"
        "• add Sunspel, Asket — favourites\n"
        "• avoid Zara — never show\n"
        "• remove COS — from either list\n"
        "• stop avoiding Zara\n"
        "Sizes\n"
        "• shoe size 42 · jacket size EU50 · dress size 38\n"
        "• remove shoe size\n"
        "Needs\n"
        "• need wool jumper, size M, under €80, by 15 Dec\n"
        "• remove need 1\n"
        "Pages\n"
        "• watch https://… — a sale or archive page\n"
        "• unwatch 1\n"
        "• /check https://… — can I read a page?\n"
        "Cards\n"
        "• 👍 / 👎 / ✅ Bought under each card\n"
        "• /why — why the last card was sent\n"
        "• /bought — your purchases\n"
        "• pause / resume · /mute — feeds\n"
        "You\n"
        "• /profile — everything I store · /forget — delete it\n"
        "• /language en | lv | ru"
    ),
    "help_admin": (
        "Admin\n"
        "• /invite — one-time invite link\n"
        "• /invite @username · /invite 123456789\n"
        "• /invite cancel — cancel unused invite links\n"
        "• /users — who has access\n"
        "• /revoke 123456789 — remove access and data"
    ),
    "unknown": (
        "I didn't understand that. Try:\n"
        "• add Sunspel · avoid Zara\n"
        "• shoe size 42\n"
        "• need wool jumper, size M, under €80, by 15 Dec\n"
        "• watch https://…\n"
        "/help lists everything."
    ),
    "unknown_command": "I don't know that command. /help lists them.",
    "non_text": "I only read text messages. /help lists what I understand.",
    "url_hint": "To watch this page for sales, send:\nwatch {url}",
    "err_size_category": (
        "Which category? For example: shoe size 42, jacket size EU50, dress size 38.\n"
        "Categories: {categories}"
    ),
    "err_size_value": "That doesn't look like a size. Examples: 42 · 42,5 · EU50 · M · M-L · 37 1/3 · W32 L34.",
    "err_size_one": "One size at a time, please — e.g. shoe size 42.",
    "err_need_item": "Tell me what you need, e.g.: need wool jumper, size M, under €80, by 15 Dec",
    "err_need_fields": (
        "Use: /needs add item; size; max price; deadline — e.g. "
        "/needs add wool jumper; M; 80; 2026-12-15. Leave a field empty to skip it."
    ),
    "err_brands_usage": "Use: /brands add Sunspel, Asket — or /brands remove COS",
    "err_avoid_usage": "Use: /avoid add Zara — or /avoid remove Zara",
    "err_needs_usage": "Use: /needs · /needs add item; size; max price; deadline · /needs remove 1",
    "err_pages_usage": "Use: /pages · /pages add https://… note · /pages remove 1",
    "err_language_usage": "Use: /language en · /language lv · /language ru",
    "err_mute_usage": "Use: /mute — list feeds · /mute <feed> · /unmute <feed>",
    "err_invite_usage": "Use: /invite — one-time link · /invite @username · /invite 123456789",
    "err_revoke_usage": "Use: /revoke 123456789 — or /revoke @username for a pending invite",
    "brands_added": "❤️ Added to favourites: {names}",
    "brands_already": "ℹ️ Already in favourites: {names}",
    "brands_moved": "↔️ Moved from avoid to favourites: {names}",
    "refused": "⚠️ Not saved (list full, or not a brand name): {names}",
    "avoid_added": "🚫 Won't show: {names}",
    "avoid_already": "ℹ️ Already avoided: {names}",
    "avoid_moved": "↔️ Moved from favourites to avoid: {names}",
    "brands_removed": "🗑 Removed from favourites: {names}",
    "avoid_removed": "✅ Showing again: {names}",
    "not_listed": "ℹ️ Not in your lists: {names}",
    "not_avoided": "ℹ️ Not on your avoid list: {names}",
    "brands_list": "❤️ Favourites: {brands}\n🚫 Avoid: {avoid}",
    "size_set": "📏 {category}: {size}",
    "size_was": " (was {old})",
    "size_same": "📏 {category} is already {size}.",
    "size_cleared": "📏 {category}: cleared.",
    "size_none": "📏 No size was set for {category}.",
    "sizes_head": "📏 Sizes:",
    "sizes_empty": "📏 No sizes yet. Example: shoe size 42",
    "need_added": "📝 Added need {n}: {need}",
    "need_no_category": (
        "ℹ️ I can't tell which garment this is, so the wardrobe can't match it yet. Name the "
        "garment, e.g. need wool jumper, size M."
    ),
    "needs_full": "📝 Your needs list is full ({max}). Remove one first: remove need 1",
    "need_removed": "✔️ Removed need {n}: {item}",
    "need_missing": "There is no need number {n}. /needs lists them.",
    "needs_head": "📝 Needs:",
    "needs_empty": "📝 No needs yet. Example: need wool jumper, size M, under €80, by 15 Dec",
    "need_size": "size {size}",
    "need_price": "max {price}",
    "need_deadline": "by {date}",
    "page_added": "🔗 Watching page {n}: {url}",
    "page_already": "🔗 Already watching page {n}: {url}",
    "pages_full": "🔗 You already watch {max} pages. Remove one first: unwatch 1",
    "page_rejected": "🔗 I can't watch that link: {reason}.",
    "reason_scheme": "only http(s) links",
    "reason_credentials": "it contains a login",
    "reason_port": "it uses a non-standard port",
    "reason_public": "only public websites",
    "reason_unresolvable": "I couldn't find that website",
    "reason_too_long": "the link is too long",
    "page_removed": "🔗 Stopped watching page {n}: {url}",
    "page_missing": "There is no such page. /pages lists them.",
    "pages_head": "🔗 Watched pages:",
    "pages_empty": "🔗 No watched pages yet. Example: watch https://www.cos.com/en_eur/men/sale",
    "wardrobe_note": (
        "ℹ️ I read your watched pages once a day and send cards for your sizes and needs: "
        "favourite brands first, avoided brands never, big logos never. /check https://… tells "
        "you whether I can read a page."
    ),
    "paused": "⏸ Paused. No cards until you write: resume",
    "already_paused": "⏸ Already paused. Write resume to continue.",
    "resumed": "▶️ Resumed. Cards will arrive again.",
    "already_running": "▶️ I'm already sending cards.",
    "language_set": "🌐 I'll reply in English.",
    "forget_confirm": (
        "This deletes your profile (brands, sizes, needs, pages), the cards I sent you, your "
        "ratings, your purchases, and the state and prices I keep for your pages. Your access "
        "stays. Delete everything?"
    ),
    "btn_forget_yes": "🗑 Yes, delete",
    "btn_forget_no": "Cancel",
    "forget_done": (
        "🧹 Deleted your profile, cards, ratings, purchases and page prices. You still have "
        "access — write anything to start again."
    ),
    "forget_cancelled": "Nothing deleted.",
    "why_none": "I haven't sent you a card yet.",
    "why": "Last card: {title}\nFeed: {feed}\nSent: {date}\nWhy: {reasons}\n{url}",
    "bought_none": "No purchases recorded yet. Tap ✅ Bought under a card.",
    "bought_head": "✅ Purchases:",
    "muted": "🔕 Muted «{feed}». /unmute {feed_id} to undo.",
    "mute_already": "🔕 «{feed}» is already muted.",
    "unmuted": "🔔 Unmuted «{feed}».",
    "unmute_already": "🔔 «{feed}» isn't muted.",
    "feeds_head": "Feeds (🔕 = muted):",
    "feeds_empty": "No feeds have posted yet.",
    "feeds_hint": "/mute <feed> · /unmute <feed>",
    "admin_only": "Only an admin can do that.",
    "invite_link": (
        "✉️ One-time invite link, valid {hours} h:\n{link}\n"
        "Forward it to the person you are inviting; they press Start. /users shows who has access."
    ),
    "invite_no_link": "I couldn't read my own @username from Telegram. Use /invite @username instead.",
    "invite_added": "✅ Invited {who}. Access starts with their first message to me.",
    "invite_already": "ℹ️ {who} already has access or an invite.",
    "revoke_member": "🚫 Removed {who} and deleted their data.",
    "revoke_invite": "🚫 Cancelled the invite for {who}.",
    "revoke_admin": "Admins are set in the app settings (DEALBOT_ADMINS) and can't be removed here.",
    "revoke_missing": "ℹ️ {who} has no access or invite.",
    "revoke_links": (
        "🔗 Also cancelled {n} unused invite link(s), so they can't be used to come back. "
        "/invite makes a new one."
    ),
    "links_cancelled": "🔗 Cancelled {n} unused invite link(s).",
    "links_none": "🔗 There are no unused invite links.",
    "revoke_handle_missing": (
        "ℹ️ No pending invite for {who}. I keep members by number, not by name: find theirs "
        "with /users, then /revoke 123456789."
    ),
    "revoke_pending": (
        "✉️ Invites still pending: {names}. If one was for the same person, cancel it with "
        "/revoke @username."
    ),
    "users_head": "👥 Access",
    "users_invites": "✉️ Pending invites: {names}",
    "users_codes": "🔗 Unused invite links: {n}",
    "via_admin": "admin",
    "via_link": "invite link",
    "via_handle": "@username invite",
    "via_id": "id invite",
    "profile_head": "👤 Your profile",
    "profile_language": "🌐 Language: {language}",
    "profile_paused": "⏸ Cards paused",
    "profile_muted": "🔕 Muted feeds: {feeds}",
    "profile_ratings": "Ratings: 👍 {up} · 👎 {down} · ✅ {bought}",
    "profile_footer": (
        "I also keep the cards I sent you, your taps on them, and each watched page's last read "
        "and prices. /forget deletes all of it."
    ),
    "profile_prices": "📈 Prices I remember from your pages: {n} garment(s), for up to 180 days",
    "toast_up": "👍 Noted",
    "toast_down": "👎 Noted — won't show it again",
    "toast_bought": "✅ Saved to your purchases",
    "toast_gone": "This card has expired.",
    "toast_muted": "🔕 Muted",
    "toast_unmuted": "🔔 Unmuted",
    "band_must-buy": "🟢 Buy now",
    "band_good": "🟡 Worth it",
    "change_new": "🆕 New",
    "change_price-drop": "📉 Price drop",
    "change_back-in-stock": "🔄 Back in stock",
    "was_claim": "shop's \"was\" {was} (its claim)",
    "prev_price": "📉 {prev} last time",
    "landed": "🚚 {landed} with delivery",
    "size_ok": "📏 EU {sizes} in stock",
    "size_unknown": "❔ size not stated — check on the page",
    "btn_up": "👍",
    "btn_down": "👎",
    "btn_bought": "✅ Bought",
    "header_count": "{count} card(s)",
    "header_dupes": "{count} already in this chat at the same price — not repeated.",
    "btn_mute": "🔕 Mute this feed",
    "btn_unmute": "🔔 Unmute",
    "cmd_profile": "What I store about you",
    "cmd_brands": "Favourite and avoided brands",
    "cmd_sizes": "Your sizes",
    "cmd_needs": "What you need to buy",
    "cmd_pages": "Watched sale pages",
    "cmd_why": "Why the last card was sent",
    "cmd_bought": "Your purchases",
    "cmd_pause": "Pause cards",
    "cmd_resume": "Resume cards",
    "cmd_mute": "Feeds you can mute",
    "cmd_language": "Language: en, lv, ru",
    "cmd_help": "Everything I understand",
    "cmd_forget": "Delete what I store about you",
    "size_ok_as_listed": "📏 {sizes} in stock",
    "wardrobe_label": "Wardrobe — your watched pages",
    "wardrobe_summary": "{shown} of {found} find(s) from {pages} page(s)",
    "wardrobe_no_sizes": "ℹ️ I read your watched pages, but you have no sizes or needs yet, so nothing can match. Add one, e.g. knitwear size M.",
    "note_need": "🎯 For your need: {need}",
    "note_no_band": "No price band for {category}: shown because it matches your need",
    "note_favourite": "❤️ A favourite brand",
    "note_fabric_unknown": "🧶 Fabric not stated — check it on the page",
    "note_memory_low": "📉 Cheapest seen in {days} days",
    "note_memory_above": "€{gap} above its {days}-day low",
    "note_memory_thin": "🕒 Not enough price history yet",
    "note_markdown": "−{pct}% vs its usual €{usual} here ({days} days)",
    "note_shop_unmapped": "🚚 Delivered price unknown: this shop is not in the channel map",
    "note_landed_unknown": "🚚 Delivered price unknown",
    "note_landed_at_least": "🚚 Delivered price unknown, at least €{amount}",
    "note_plus_unknown": "🚚 ≈€{amount} + costs not known",
    "page_failed": "⚠️ I couldn't read page {n} ({host}): {reason}. I'll keep trying each day — /pages shows its state, unwatch {n} stops it.",
    "page_recovered": "✅ Page {n} ({host}) can be read again.",
    "page_state_ok": "✅ read {date} · {count} product(s)",
    "page_state_failed": "⚠️ {reason}",
    "page_state_new": "⏳ not read yet",
    "fail_robots": "the site's robots.txt does not allow automated reading",
    "fail_robots_unreachable": "its robots.txt could not be read, so I may not read the page",
    "fail_refused_url": "the link is not a public web page",
    "fail_redirect_refused": "it redirects to something that is not a public website",
    "fail_too_many_redirects": "it redirects too many times",
    "fail_unresolvable": "the website could not be found",
    "fail_private_address": "the website now points to a private address",
    "fail_network": "the website did not answer",
    "fail_blocked": "the website refused automated reading (HTTP 401/403)",
    "fail_not_found": "the page no longer exists (HTTP 404)",
    "fail_rate_limited": "the website asked me to slow down (HTTP 429)",
    "fail_server_error": "the website had an error (HTTP 5xx)",
    "fail_http_error": "the website answered with an unexpected status",
    "fail_too_large": "the page is too large to read",
    "fail_budget": "I ran out of time for this check — try again later",
    "fail_unreadable": "I could not make sense of the page's content",
    "fail_not_recognised": "I don't recognise the page: no products with prices (it may load them with JavaScript)",
    "fail_no_prices": "it links to products but shows no prices",
    "fail_currency": "its prices are not in euros, or it does not say which currency",
    "check_usage": "Use: /check https://… — I tell you whether I can read that page.",
    "check_running": "🔎 Checking {host}…",
    "check_ok": "✅ Readable: {host}",
    "check_bad": "❌ Not readable: {reason}.",
    "check_platform": "• read as: {platform}",
    "check_products": "• {count} product(s) with prices, in {currency}",
    "check_sizes": "• sizes listed for {count} of {total}",
    "check_fabric": "• fabric stated for {count} of {total}",
    "check_fabric_page": "• fabric on a product's own page: {answer}",
    "check_yes": "yes",
    "check_no": "no",
    "check_robots": "• robots.txt allows it",
    "check_watch": "To watch it: watch {url}",
    "check_watching": "You already watch it (page {n}).",
    "brand_offer_page": "💡 {brand}: {label}\n{url}",
    "brand_offer_unverified": "(from the market research of {date}; not opened live yet — /check it before relying on it)",
    "brand_offer_move": "Best move: {move}",
    "brand_offer_warning": "⚠️ {brand}: {warning}",
    "brand_offer_webshop": "💡 {brand}: no sale page recorded yet. Its shop: {url} — find the sale page there and send: watch <link>",
    "brand_offer_none": "💡 {brand}: no sale page recorded yet. When you find one, send: watch <link>",
    "btn_watch": "👀 Watch: {label}",
    "toast_watching": "👀 Watching",
    "cmd_check": "Can you read this page?",
}

_LV: dict[str, str] = {
    "welcome": (
        "👋 Sveiki! Esmu dealScout mājsaimniecības palīgs — automātisks bots, nevis cilvēks. "
        "Sūtu piedāvājumus kartītēs ar pogām 👍 / 👎 / ✅ Nopirkts un glabāju tavus mīļākos "
        "zīmolus, izmērus, vajadzības un lapas, kurām sekot.\n"
        "Pamēģini: pievieno Sunspel, Asket · apavu izmērs 42 · vajag vilnas džemperi, izmērs M, "
        "līdz 80 €\n"
        "/help — visas iespējas. /profile — ko glabāju; /forget — izdzēst to."
    ),
    "welcome_back": "👋 Prieks tevi atkal redzēt. /help — ko es protu.",
    "stranger": (
        "Šis ir privāts mājsaimniecības bots. Ja kāds tevi uzaicināja, nosūti viņam šo numuru: "
        "{chat_id}"
    ),
    "stranger_bad_link": (
        "Šī ielūguma saite ir beigusies vai jau izmantota — palūdz jaunu. Tavs numurs: {chat_id}"
    ),
    "help": (
        "Glabāju tavu iepirkšanās profilu un sūtu piedāvājumus kartītēs.\n\n"
        "Zīmoli\n"
        "• pievieno Sunspel, Asket — izlase\n"
        "• nepatīk Zara — nerādīt\n"
        "• noņem COS — no jebkura saraksta\n"
        "• vairs neizvairies no Zara\n"
        "Izmēri\n"
        "• apavu izmērs 42 · žaketes izmērs 50 · kleitas izmērs 38\n"
        "• dzēs apavu izmēru\n"
        "Vajadzības\n"
        "• vajag vilnas džemperi, izmērs M, līdz 80 €, līdz 15.12.\n"
        "• izsvītro 1\n"
        "Lapas\n"
        "• seko https://… — izpārdošanas vai arhīva lapa\n"
        "• noņem lapu 1\n"
        "• /check https://… — vai varu nolasīt lapu?\n"
        "Kartītes\n"
        "• 👍 / 👎 / ✅ Nopirkts zem katras kartītes\n"
        "• /why — kāpēc atsūtīju pēdējo kartīti\n"
        "• /bought — tavi pirkumi\n"
        "• pauze / turpini · /mute — plūsmas\n"
        "Tu\n"
        "• /profile — viss, ko glabāju · /forget — dzēst to\n"
        "• /language en | lv | ru"
    ),
    "help_admin": (
        "Administratoram\n"
        "• /invite — vienreizēja ielūguma saite\n"
        "• /invite @lietotājvārds · /invite 123456789\n"
        "• /invite cancel — atcelt neizmantotās ielūguma saites\n"
        "• /users — kam ir piekļuve\n"
        "• /revoke 123456789 — atņemt piekļuvi un dzēst datus"
    ),
    "unknown": (
        "Nesapratu. Pamēģini:\n"
        "• pievieno Sunspel · nepatīk Zara\n"
        "• apavu izmērs 42\n"
        "• vajag vilnas džemperi, izmērs M, līdz 80 €, līdz 15.12.\n"
        "• seko https://…\n"
        "/help — visas iespējas."
    ),
    "unknown_command": "Šādu komandu nezinu. /help parāda visas.",
    "non_text": "Lasu tikai teksta ziņas. /help — ko saprotu.",
    "url_hint": "Lai sekotu šai lapai, uzraksti:\nseko {url}",
    "err_size_category": (
        "Kurai kategorijai? Piemēram: apavu izmērs 42, žaketes izmērs 50, kleitas izmērs 38.\n"
        "Kategorijas: {categories}"
    ),
    "err_size_value": "Tas neizskatās pēc izmēra. Piemēri: 42 · 42,5 · EU50 · M · M-L · 37 1/3 · W32 L34.",
    "err_size_one": "Pa vienam izmēram, lūdzu — piemēram, apavu izmērs 42.",
    "err_need_item": (
        "Uzraksti, kas vajadzīgs, piemēram: vajag vilnas džemperi, izmērs M, līdz 80 €, līdz 15.12."
    ),
    "err_need_fields": (
        "Formāts: /needs add lieta; izmērs; maks. cena; termiņš — piemēram, "
        "/needs add vilnas džemperis; M; 80; 2026-12-15. Lauku var atstāt tukšu."
    ),
    "err_brands_usage": "Formāts: /brands add Sunspel, Asket — vai /brands remove COS",
    "err_avoid_usage": "Formāts: /avoid add Zara — vai /avoid remove Zara",
    "err_needs_usage": (
        "Formāts: /needs · /needs add lieta; izmērs; maks. cena; termiņš · /needs remove 1"
    ),
    "err_pages_usage": "Formāts: /pages · /pages add https://… piezīme · /pages remove 1",
    "err_language_usage": "Formāts: /language en · /language lv · /language ru",
    "err_mute_usage": "Formāts: /mute — plūsmu saraksts · /mute <plūsma> · /unmute <plūsma>",
    "err_invite_usage": (
        "Formāts: /invite — vienreizēja saite · /invite @lietotājvārds · /invite 123456789"
    ),
    "err_revoke_usage": "Formāts: /revoke 123456789 — vai /revoke @lietotājvārds neizmantotam ielūgumam",
    "brands_added": "❤️ Pievienoju izlasei: {names}",
    "brands_already": "ℹ️ Jau izlasē: {names}",
    "brands_moved": "↔️ Pārcēlu no «Nerādīt» uz izlasi: {names}",
    "refused": "⚠️ Nesaglabāju (saraksts ir pilns vai tas nav zīmola nosaukums): {names}",
    "avoid_added": "🚫 Vairs nerādīšu: {names}",
    "avoid_already": "ℹ️ Jau sarakstā «Nerādīt»: {names}",
    "avoid_moved": "↔️ Pārcēlu no izlases uz «Nerādīt»: {names}",
    "brands_removed": "🗑 Izņēmu no izlases: {names}",
    "avoid_removed": "✅ Atkal rādīšu: {names}",
    "not_listed": "ℹ️ Nav tavos sarakstos: {names}",
    "not_avoided": "ℹ️ Nav sarakstā «Nerādīt»: {names}",
    "brands_list": "❤️ Izlase: {brands}\n🚫 Nerādīt: {avoid}",
    "size_set": "📏 {category}: {size}",
    "size_was": " (iepriekš {old})",
    "size_same": "📏 {category}: jau {size}.",
    "size_cleared": "📏 {category}: izdzēsu.",
    "size_none": "📏 {category}: izmērs nebija norādīts.",
    "sizes_head": "📏 Izmēri:",
    "sizes_empty": "📏 Izmēru vēl nav. Piemērs: apavu izmērs 42",
    "need_added": "📝 Pievienoju vajadzību {n}: {need}",
    "need_no_category": (
        "ℹ️ Nevaru saprast, kāds tas ir apģērbs, tāpēc garderobe to vēl nevar atrast. Nosauc "
        "apģērbu, piem.: vajag vilnas džemperi, izmērs M."
    ),
    "needs_full": "📝 Vajadzību saraksts ir pilns ({max}). Vispirms izsvītro kādu: izsvītro 1",
    "need_removed": "✔️ Izsvītroju {n}: {item}",
    "need_missing": "Vajadzības nr. {n} nav. /needs parāda sarakstu.",
    "needs_head": "📝 Vajadzības:",
    "needs_empty": (
        "📝 Vajadzību vēl nav. Piemērs: vajag vilnas džemperi, izmērs M, līdz 80 €, līdz 15.12."
    ),
    "need_size": "izmērs {size}",
    "need_price": "līdz {price}",
    "need_deadline": "termiņš {date}",
    "page_added": "🔗 Sekoju lapai {n}: {url}",
    "page_already": "🔗 Lapai {n} jau sekoju: {url}",
    "pages_full": "🔗 Tu jau seko {max} lapām. Vispirms noņem kādu: noņem lapu 1",
    "page_rejected": "🔗 Šai saitei nevaru sekot: {reason}.",
    "reason_scheme": "der tikai http(s) saites",
    "reason_credentials": "saitē ir pieteikšanās dati",
    "reason_port": "saitē ir nestandarta ports",
    "reason_public": "der tikai publiskas vietnes",
    "reason_unresolvable": "neatradu šādu vietni",
    "reason_too_long": "saite ir pārāk gara",
    "page_removed": "🔗 Vairs nesekoju lapai {n}: {url}",
    "page_missing": "Šādas lapas nav. /pages parāda sarakstu.",
    "pages_head": "🔗 Lapas, kurām sekoju:",
    "pages_empty": "🔗 Lapu vēl nav. Piemērs: seko https://www.cos.com/en_eur/men/sale",
    "wardrobe_note": (
        "ℹ️ Reizi dienā nolasu tavas lapas un sūtu kartītes tavos izmēros un vajadzībām: "
        "mīļākos zīmolus pirmos, izvairāmos nekad, lielus logo nekad. /check https://… pasaka, "
        "vai lapu varu nolasīt."
    ),
    "paused": "⏸ Pauze. Kartītes nesūtīšu, kamēr neuzrakstīsi: turpini",
    "already_paused": "⏸ Jau ir pauze. Uzraksti «turpini», lai turpinātu.",
    "resumed": "▶️ Turpinu. Kartītes atkal nāks.",
    "already_running": "▶️ Kartītes jau sūtu.",
    "language_set": "🌐 Turpmāk atbildēšu latviski.",
    "forget_confirm": (
        "Tiks izdzēsts tavs profils (zīmoli, izmēri, vajadzības, lapas), tev sūtītās kartītes, "
        "vērtējumi, pirkumi un tavu lapu stāvoklis un cenas. Piekļuve paliks. Dzēst visu?"
    ),
    "btn_forget_yes": "🗑 Jā, dzēst",
    "btn_forget_no": "Atcelt",
    "forget_done": (
        "🧹 Izdzēsu tavu profilu, kartītes, vērtējumus, pirkumus un lapu cenas. Piekļuve tev "
        "saglabājas — uzraksti jebko, lai sāktu no jauna."
    ),
    "forget_cancelled": "Neko neizdzēsu.",
    "why_none": "Vēl neesmu sūtījis nevienu kartīti.",
    "why": "Pēdējā kartīte: {title}\nPlūsma: {feed}\nNosūtīta: {date}\nKāpēc: {reasons}\n{url}",
    "bought_none": "Pirkumu vēl nav. Spied ✅ Nopirkts zem kartītes.",
    "bought_head": "✅ Pirkumi:",
    "muted": "🔕 Izslēdzu «{feed}». /unmute {feed_id} — ieslēgt atpakaļ.",
    "mute_already": "🔕 «{feed}» jau ir izslēgta.",
    "unmuted": "🔔 Ieslēdzu «{feed}».",
    "unmute_already": "🔔 «{feed}» nav izslēgta.",
    "feeds_head": "Plūsmas (🔕 = izslēgta):",
    "feeds_empty": "Neviena plūsma vēl nav sūtījusi kartītes.",
    "feeds_hint": "/mute <plūsma> · /unmute <plūsma>",
    "admin_only": "To var tikai administrators.",
    "invite_link": (
        "✉️ Vienreizēja ielūguma saite, derīga {hours} h:\n{link}\n"
        "Pārsūti to cilvēkam, kuru aicini; viņam jāspiež Start. /users parāda, kam ir piekļuve."
    ),
    "invite_no_link": (
        "Neizdevās nolasīt manu @lietotājvārdu no Telegram. Izmanto /invite @lietotājvārds."
    ),
    "invite_added": "✅ Uzaicināju {who}. Piekļuve sāksies ar pirmo ziņu man.",
    "invite_already": "ℹ️ {who} jau ir piekļuve vai ielūgums.",
    "revoke_member": "🚫 Atņēmu piekļuvi {who} un izdzēsu datus.",
    "revoke_invite": "🚫 Atcēlu ielūgumu {who}.",
    "revoke_admin": (
        "Administratori ir norādīti lietotnes iestatījumos (DEALBOT_ADMINS), un šeit tos noņemt "
        "nevar."
    ),
    "revoke_missing": "ℹ️ {who} nav ne piekļuves, ne ielūguma.",
    "revoke_links": (
        "🔗 Atcēlu arī {n} neizmantotu(-as) ielūguma saiti(-es), lai ar tām nevarētu "
        "atgriezties. /invite izveido jaunu."
    ),
    "links_cancelled": "🔗 Atcēlu {n} neizmantotu(-as) ielūguma saiti(-es).",
    "links_none": "🔗 Neizmantotu ielūguma saišu nav.",
    "revoke_handle_missing": (
        "ℹ️ {who} nav neizmantota ielūguma. Dalībniekus glabāju pēc numura, nevis vārda: "
        "atrodi to ar /users un tad /revoke 123456789."
    ),
    "revoke_pending": (
        "✉️ Vēl neizmantoti ielūgumi: {names}. Ja kāds bija tam pašam cilvēkam, atcel to ar "
        "/revoke @lietotājvārds."
    ),
    "users_head": "👥 Piekļuve",
    "users_invites": "✉️ Neizmantoti ielūgumi: {names}",
    "users_codes": "🔗 Neizmantotas ielūguma saites: {n}",
    "via_admin": "administrators",
    "via_link": "ielūguma saite",
    "via_handle": "@lietotājvārda ielūgums",
    "via_id": "id ielūgums",
    "profile_head": "👤 Tavs profils",
    "profile_language": "🌐 Valoda: {language}",
    "profile_paused": "⏸ Kartītes apturētas",
    "profile_muted": "🔕 Izslēgtās plūsmas: {feeds}",
    "profile_ratings": "Vērtējumi: 👍 {up} · 👎 {down} · ✅ {bought}",
    "profile_footer": (
        "Glabāju arī tev sūtītās kartītes, tavus vērtējumus un katras lapas pēdējo nolasījumu un "
        "cenas. /forget to visu izdzēš."
    ),
    "profile_prices": "📈 Cenas, ko atceros no tavām lapām: {n} preces, līdz 180 dienām",
    "toast_up": "👍 Pierakstīju",
    "toast_down": "👎 Pierakstīju — vairs nerādīšu",
    "toast_bought": "✅ Saglabāju pirkumos",
    "toast_gone": "Šī kartīte vairs nav aktuāla.",
    "toast_muted": "🔕 Izslēgts",
    "toast_unmuted": "🔔 Ieslēgts",
    "band_must-buy": "🟢 Pērc tagad",
    "band_good": "🟡 Vērts apsvērt",
    "change_new": "🆕 Jauns",
    "change_price-drop": "📉 Cena kritās",
    "change_back-in-stock": "🔄 Atkal pieejams",
    "was_claim": "veikala \"bija\" {was} (tā apgalvojums)",
    "prev_price": "📉 iepriekš {prev}",
    "landed": "🚚 {landed} ar piegādi",
    "size_ok": "📏 EU {sizes} ir pieejams",
    "size_unknown": "❔ izmērs nav norādīts — pārbaudi lapā",
    "btn_up": "👍",
    "btn_down": "👎",
    "btn_bought": "✅ Nopirkts",
    "header_count": "Kartītes: {count}",
    "header_dupes": "{count} jau ir šajā čatā par to pašu cenu — neatkārtoju.",
    "btn_mute": "🔕 Izslēgt šo plūsmu",
    "btn_unmute": "🔔 Ieslēgt",
    "cmd_profile": "Ko par tevi glabāju",
    "cmd_brands": "Izlase un «Nerādīt»",
    "cmd_sizes": "Tavi izmēri",
    "cmd_needs": "Ko vajag nopirkt",
    "cmd_pages": "Lapas, kurām sekoju",
    "cmd_why": "Kāpēc atsūtīju pēdējo kartīti",
    "cmd_bought": "Tavi pirkumi",
    "cmd_pause": "Apturēt kartītes",
    "cmd_resume": "Atsākt kartītes",
    "cmd_mute": "Plūsmas, ko var izslēgt",
    "cmd_language": "Valoda: en, lv, ru",
    "cmd_help": "Viss, ko saprotu",
    "cmd_forget": "Dzēst, ko par tevi glabāju",
    "size_ok_as_listed": "📏 Pieejams: {sizes}",
    "wardrobe_label": "Garderobe — tavas lapas",
    "wardrobe_summary": "{shown} no {found} atradumiem, lapas: {pages}",
    "wardrobe_no_sizes": "ℹ️ Nolasīju tavas lapas, bet tev vēl nav izmēru vai vajadzību, tāpēc nekas neder. Pievieno, piemēram: džemperu izmērs M.",
    "note_need": "🎯 Tavai vajadzībai: {need}",
    "note_no_band": "Kategorijai «{category}» nav cenu robežu: rādu, jo atbilst vajadzībai",
    "note_favourite": "❤️ Mīļākais zīmols",
    "note_fabric_unknown": "🧶 Sastāvs nav norādīts — pārbaudi lapā",
    "note_memory_low": "📉 Lētākā cena {days} dienās",
    "note_memory_above": "€{gap} virs {days} dienu zemākās cenas",
    "note_memory_thin": "🕒 Cenu vēsture vēl par īsu",
    "note_markdown": "−{pct}% pret parasto €{usual} šeit ({days} dienas)",
    "note_shop_unmapped": "🚚 Cena ar piegādi nav zināma: šī veikala nav kanālu kartē",
    "note_landed_unknown": "🚚 Cena ar piegādi nav zināma",
    "note_landed_at_least": "🚚 Cena ar piegādi nav zināma, vismaz €{amount}",
    "note_plus_unknown": "🚚 ≈€{amount} + nezināmas izmaksas",
    "page_failed": "⚠️ Nevarēju nolasīt lapu {n} ({host}): {reason}. Mēģināšu katru dienu — /pages rāda tās stāvokli, «noņem lapu {n}» to pārtrauc.",
    "page_recovered": "✅ Lapu {n} ({host}) atkal var nolasīt.",
    "page_state_ok": "✅ nolasīta {date} · preces: {count}",
    "page_state_failed": "⚠️ {reason}",
    "page_state_new": "⏳ vēl nav nolasīta",
    "fail_robots": "vietnes robots.txt neļauj automātisku lasīšanu",
    "fail_robots_unreachable": "tās robots.txt nevarēja nolasīt, tāpēc lapu lasīt nedrīkstu",
    "fail_refused_url": "saite nav publiska tīmekļa lapa",
    "fail_redirect_refused": "tā pāradresē uz kaut ko, kas nav publiska vietne",
    "fail_too_many_redirects": "tā pāradresē pārāk daudz reižu",
    "fail_unresolvable": "vietni nevarēja atrast",
    "fail_private_address": "vietne tagad norāda uz privātu adresi",
    "fail_network": "vietne neatbildēja",
    "fail_blocked": "vietne atteica automātisku lasīšanu (HTTP 401/403)",
    "fail_not_found": "lapa vairs nepastāv (HTTP 404)",
    "fail_rate_limited": "vietne lūdza lasīt lēnāk (HTTP 429)",
    "fail_server_error": "vietnei bija kļūda (HTTP 5xx)",
    "fail_http_error": "vietne atbildēja ar negaidītu statusu",
    "fail_too_large": "lapa ir pārāk liela, lai to nolasītu",
    "fail_budget": "šai pārbaudei pietrūka laika — pamēģini vēlāk",
    "fail_unreadable": "nevarēju saprast lapas saturu",
    "fail_not_recognised": "neatpazīstu lapu: nav preču ar cenām (iespējams, tās ielādē JavaScript)",
    "fail_no_prices": "tajā ir saites uz precēm, bet nav cenu",
    "fail_currency": "cenas nav eiro vai nav norādīts, kādā valūtā",
    "check_usage": "Lieto: /check https://… — pateikšu, vai varu šo lapu nolasīt.",
    "check_running": "🔎 Pārbaudu {host}…",
    "check_ok": "✅ Nolasāma: {host}",
    "check_bad": "❌ Nav nolasāma: {reason}.",
    "check_platform": "• lasīta kā: {platform}",
    "check_products": "• preces ar cenām: {count}, valūta {currency}",
    "check_sizes": "• izmēri norādīti {count} no {total}",
    "check_fabric": "• sastāvs norādīts {count} no {total}",
    "check_fabric_page": "• sastāvs preces lapā: {answer}",
    "check_yes": "jā",
    "check_no": "nē",
    "check_robots": "• robots.txt to atļauj",
    "check_watch": "Lai sekotu: seko {url}",
    "check_watching": "Tu jau seko tai (lapa {n}).",
    "brand_offer_page": "💡 {brand}: {label}\n{url}",
    "brand_offer_unverified": "(no {date} tirgus izpētes; vēl nav atvērta tiešsaistē — pirms paļaujies, pārbaudi ar /check)",
    "brand_offer_move": "Labākais gājiens: {move}",
    "brand_offer_warning": "⚠️ {brand}: {warning}",
    "brand_offer_webshop": "💡 {brand}: izpārdošanas lapa vēl nav zināma. Veikals: {url} — atrodi tur izpārdošanas lapu un sūti: seko <saite>",
    "brand_offer_none": "💡 {brand}: izpārdošanas lapa vēl nav zināma. Kad atrodi, sūti: seko <saite>",
    "btn_watch": "👀 Sekot: {label}",
    "toast_watching": "👀 Sekoju",
    "cmd_check": "Vai vari nolasīt šo lapu?",
}

_RU: dict[str, str] = {
    "welcome": (
        "👋 Привет! Я помощник dealScout для семьи — автоматический бот, а не человек. "
        "Присылаю предложения карточками с кнопками 👍 / 👎 / ✅ Куплено и храню твои любимые "
        "бренды, размеры, список покупок и страницы, за которыми слежу.\n"
        "Попробуй: добавь Sunspel, Asket · размер обуви 42 · нужен шерстяной свитер, размер M, "
        "до 80 €\n"
        "/help — все возможности. /profile — что я храню; /forget — удалить."
    ),
    "welcome_back": "👋 С возвращением. /help — что я умею.",
    "stranger": (
        "Это частный семейный бот. Если тебя пригласили, отправь пригласившему этот номер: "
        "{chat_id}"
    ),
    "stranger_bad_link": (
        "Эта ссылка-приглашение истекла или уже использована — попроси новую. Твой номер: "
        "{chat_id}"
    ),
    "help": (
        "Храню твой профиль покупок и присылаю предложения карточками.\n\n"
        "Бренды\n"
        "• добавь Sunspel, Asket — избранное\n"
        "• избегай Zara — не показывать\n"
        "• убери COS — из любого списка\n"
        "• больше не избегай Zara\n"
        "Размеры\n"
        "• размер обуви 42 · размер пиджака 50 · размер платья 38\n"
        "• удали размер обуви\n"
        "Список покупок\n"
        "• нужен шерстяной свитер, размер M, до 80 €, к 15 декабря\n"
        "• вычеркни 1\n"
        "Страницы\n"
        "• следи за https://… — страница распродажи или архива\n"
        "• убери страницу 1\n"
        "• /check https://… — могу ли я прочитать страницу?\n"
        "Карточки\n"
        "• 👍 / 👎 / ✅ Куплено под каждой карточкой\n"
        "• /why — почему пришла последняя карточка\n"
        "• /bought — твои покупки\n"
        "• пауза / продолжай · /mute — ленты\n"
        "Ты\n"
        "• /profile — всё, что я храню · /forget — удалить\n"
        "• /language en | lv | ru"
    ),
    "help_admin": (
        "Администратору\n"
        "• /invite — одноразовая ссылка-приглашение\n"
        "• /invite @имя · /invite 123456789\n"
        "• /invite cancel — отменить неиспользованные ссылки\n"
        "• /users — у кого есть доступ\n"
        "• /revoke 123456789 — убрать доступ и данные"
    ),
    "unknown": (
        "Не понял. Попробуй:\n"
        "• добавь Sunspel · избегай Zara\n"
        "• размер обуви 42\n"
        "• нужен шерстяной свитер, размер M, до 80 €, к 15 декабря\n"
        "• следи за https://…\n"
        "/help — все возможности."
    ),
    "unknown_command": "Такой команды не знаю. /help покажет все.",
    "non_text": "Я читаю только текст. /help — что я понимаю.",
    "url_hint": "Чтобы следить за этой страницей, напиши:\nследи за {url}",
    "err_size_category": (
        "Для какой категории? Например: размер обуви 42, размер пиджака 50, размер платья 38.\n"
        "Категории: {categories}"
    ),
    "err_size_value": "Не похоже на размер. Примеры: 42 · 42,5 · EU50 · M · M-L · 37 1/3 · W32 L34.",
    "err_size_one": "По одному размеру за раз — например, размер обуви 42.",
    "err_need_item": (
        "Напиши, что нужно, например: нужен шерстяной свитер, размер M, до 80 €, к 15 декабря"
    ),
    "err_need_fields": (
        "Формат: /needs add вещь; размер; макс. цена; срок — например, "
        "/needs add шерстяной свитер; M; 80; 2026-12-15. Поле можно оставить пустым."
    ),
    "err_brands_usage": "Формат: /brands add Sunspel, Asket — или /brands remove COS",
    "err_avoid_usage": "Формат: /avoid add Zara — или /avoid remove Zara",
    "err_needs_usage": "Формат: /needs · /needs add вещь; размер; макс. цена; срок · /needs remove 1",
    "err_pages_usage": "Формат: /pages · /pages add https://… заметка · /pages remove 1",
    "err_language_usage": "Формат: /language en · /language lv · /language ru",
    "err_mute_usage": "Формат: /mute — список лент · /mute <лента> · /unmute <лента>",
    "err_invite_usage": "Формат: /invite — одноразовая ссылка · /invite @имя · /invite 123456789",
    "err_revoke_usage": "Формат: /revoke 123456789 — или /revoke @имя для неиспользованного приглашения",
    "brands_added": "❤️ Добавил в избранное: {names}",
    "brands_already": "ℹ️ Уже в избранном: {names}",
    "brands_moved": "↔️ Перенёс из «Не показывать» в избранное: {names}",
    "refused": "⚠️ Не сохранил (список полон или это не название бренда): {names}",
    "avoid_added": "🚫 Больше не покажу: {names}",
    "avoid_already": "ℹ️ Уже в «Не показывать»: {names}",
    "avoid_moved": "↔️ Перенёс из избранного в «Не показывать»: {names}",
    "brands_removed": "🗑 Убрал из избранного: {names}",
    "avoid_removed": "✅ Снова показываю: {names}",
    "not_listed": "ℹ️ Нет в твоих списках: {names}",
    "not_avoided": "ℹ️ Нет в «Не показывать»: {names}",
    "brands_list": "❤️ Избранное: {brands}\n🚫 Не показывать: {avoid}",
    "size_set": "📏 {category}: {size}",
    "size_was": " (было {old})",
    "size_same": "📏 {category}: уже {size}.",
    "size_cleared": "📏 {category}: удалил.",
    "size_none": "📏 {category}: размер не был задан.",
    "sizes_head": "📏 Размеры:",
    "sizes_empty": "📏 Размеров пока нет. Пример: размер обуви 42",
    "need_added": "📝 Добавил в список ({n}): {need}",
    "need_no_category": (
        "ℹ️ Не понимаю, что это за вещь, поэтому гардероб пока не сможет её найти. Назови вещь, "
        "например: нужен шерстяной свитер, размер M."
    ),
    "needs_full": "📝 Список полон ({max}). Сначала вычеркни что-нибудь: вычеркни 1",
    "need_removed": "✔️ Вычеркнул {n}: {item}",
    "need_missing": "Пункта {n} нет. /needs покажет список.",
    "needs_head": "📝 Нужно купить:",
    "needs_empty": "📝 Список пуст. Пример: нужен шерстяной свитер, размер M, до 80 €, к 15 декабря",
    "need_size": "размер {size}",
    "need_price": "до {price}",
    "need_deadline": "срок {date}",
    "page_added": "🔗 Слежу за страницей {n}: {url}",
    "page_already": "🔗 Уже слежу (страница {n}): {url}",
    "pages_full": "🔗 Ты уже следишь за {max} страницами. Сначала убери одну: убери страницу 1",
    "page_rejected": "🔗 За этой ссылкой следить не могу: {reason}.",
    "reason_scheme": "подходят только ссылки http(s)",
    "reason_credentials": "в ссылке есть логин",
    "reason_port": "в ссылке нестандартный порт",
    "reason_public": "подходят только публичные сайты",
    "reason_unresolvable": "не нашёл такой сайт",
    "reason_too_long": "ссылка слишком длинная",
    "page_removed": "🔗 Больше не слежу за страницей {n}: {url}",
    "page_missing": "Такой страницы нет. /pages покажет список.",
    "pages_head": "🔗 Страницы, за которыми слежу:",
    "pages_empty": "🔗 Страниц пока нет. Пример: следи за https://www.cos.com/en_eur/men/sale",
    "wardrobe_note": (
        "ℹ️ Раз в день я читаю твои страницы и присылаю карточки под твои размеры и список: "
        "любимые бренды первыми, нежелательные никогда, крупные логотипы никогда. /check https://… "
        "скажет, могу ли я прочитать страницу."
    ),
    "paused": "⏸ Пауза. Карточки не пришлю, пока не напишешь: продолжай",
    "already_paused": "⏸ Уже на паузе. Напиши «продолжай», чтобы продолжить.",
    "resumed": "▶️ Продолжаю. Карточки снова будут приходить.",
    "already_running": "▶️ Карточки и так приходят.",
    "language_set": "🌐 Теперь отвечаю по-русски.",
    "forget_confirm": (
        "Удалю твой профиль (бренды, размеры, список, страницы), отправленные тебе карточки, "
        "оценки, покупки, а также состояние и цены твоих страниц. Доступ останется. Удалить всё?"
    ),
    "btn_forget_yes": "🗑 Да, удалить",
    "btn_forget_no": "Отмена",
    "forget_done": (
        "🧹 Удалил твой профиль, карточки, оценки, покупки и цены страниц. Доступ остался — напиши "
        "что угодно, чтобы начать заново."
    ),
    "forget_cancelled": "Ничего не удалил.",
    "why_none": "Я ещё не присылал карточек.",
    "why": "Последняя карточка: {title}\nЛента: {feed}\nОтправлена: {date}\nПочему: {reasons}\n{url}",
    "bought_none": "Покупок пока нет. Нажми ✅ Куплено под карточкой.",
    "bought_head": "✅ Покупки:",
    "muted": "🔕 Отключил «{feed}». /unmute {feed_id} — включить обратно.",
    "mute_already": "🔕 «{feed}» уже отключена.",
    "unmuted": "🔔 Включил «{feed}».",
    "unmute_already": "🔔 «{feed}» не отключена.",
    "feeds_head": "Ленты (🔕 = отключена):",
    "feeds_empty": "Ни одна лента ещё ничего не присылала.",
    "feeds_hint": "/mute <лента> · /unmute <лента>",
    "admin_only": "Это может только администратор.",
    "invite_link": (
        "✉️ Одноразовая ссылка-приглашение, действует {hours} ч:\n{link}\n"
        "Перешли её тому, кого приглашаешь; ему нужно нажать Start. /users покажет, у кого есть "
        "доступ."
    ),
    "invite_no_link": "Не удалось узнать моё @имя в Telegram. Используй /invite @имя.",
    "invite_added": "✅ Пригласил {who}. Доступ появится с первым сообщением мне.",
    "invite_already": "ℹ️ У {who} уже есть доступ или приглашение.",
    "revoke_member": "🚫 Убрал доступ {who} и удалил данные.",
    "revoke_invite": "🚫 Отменил приглашение для {who}.",
    "revoke_admin": (
        "Администраторы задаются в настройках приложения (DEALBOT_ADMINS), здесь их убрать нельзя."
    ),
    "revoke_missing": "ℹ️ У {who} нет ни доступа, ни приглашения.",
    "revoke_links": (
        "🔗 Также отменил неиспользованные ссылки-приглашения ({n}), чтобы по ним нельзя "
        "было вернуться. /invite создаст новую."
    ),
    "links_cancelled": "🔗 Отменил неиспользованные ссылки-приглашения: {n}.",
    "links_none": "🔗 Неиспользованных ссылок-приглашений нет.",
    "revoke_handle_missing": (
        "ℹ️ Для {who} нет ожидающего приглашения. Участников храню по номеру, а не по имени: "
        "найди его в /users, затем /revoke 123456789."
    ),
    "revoke_pending": (
        "✉️ Ещё ждут приглашения: {names}. Если какое-то было для того же человека, отмени "
        "его: /revoke @имя."
    ),
    "users_head": "👥 Доступ",
    "users_invites": "✉️ Ожидают: {names}",
    "users_codes": "🔗 Неиспользованных ссылок: {n}",
    "via_admin": "администратор",
    "via_link": "ссылка-приглашение",
    "via_handle": "приглашение по @имени",
    "via_id": "приглашение по id",
    "profile_head": "👤 Твой профиль",
    "profile_language": "🌐 Язык: {language}",
    "profile_paused": "⏸ Карточки на паузе",
    "profile_muted": "🔕 Отключённые ленты: {feeds}",
    "profile_ratings": "Оценки: 👍 {up} · 👎 {down} · ✅ {bought}",
    "profile_footer": (
        "Ещё я храню отправленные тебе карточки, твои оценки, а также последнее чтение и цены "
        "каждой страницы. /forget удалит всё это."
    ),
    "profile_prices": "📈 Цены с твоих страниц, которые я помню: товаров {n}, до 180 дней",
    "toast_up": "👍 Записал",
    "toast_down": "👎 Записал — больше не покажу",
    "toast_bought": "✅ Сохранил в покупках",
    "toast_gone": "Эта карточка устарела.",
    "toast_muted": "🔕 Отключено",
    "toast_unmuted": "🔔 Включено",
    "band_must-buy": "🟢 Брать сейчас",
    "band_good": "🟡 Стоит взять",
    "change_new": "🆕 Новое",
    "change_price-drop": "📉 Цена снизилась",
    "change_back-in-stock": "🔄 Снова в наличии",
    "was_claim": "«было» по версии магазина: {was}",
    "prev_price": "📉 в прошлый раз {prev}",
    "landed": "🚚 {landed} с доставкой",
    "size_ok": "📏 EU {sizes} в наличии",
    "size_unknown": "❔ размер не указан — проверь на странице",
    "btn_up": "👍",
    "btn_down": "👎",
    "btn_bought": "✅ Куплено",
    "header_count": "Карточек: {count}",
    "header_dupes": "{count} уже есть в этом чате по той же цене — не повторяю.",
    "btn_mute": "🔕 Отключить ленту",
    "btn_unmute": "🔔 Включить",
    "cmd_profile": "Что я о тебе храню",
    "cmd_brands": "Избранное и «Не показывать»",
    "cmd_sizes": "Твои размеры",
    "cmd_needs": "Что нужно купить",
    "cmd_pages": "Страницы, за которыми слежу",
    "cmd_why": "Почему пришла последняя карточка",
    "cmd_bought": "Твои покупки",
    "cmd_pause": "Поставить карточки на паузу",
    "cmd_resume": "Возобновить карточки",
    "cmd_mute": "Ленты, которые можно отключить",
    "cmd_language": "Язык: en, lv, ru",
    "cmd_help": "Всё, что я понимаю",
    "cmd_forget": "Удалить то, что я храню",
    "size_ok_as_listed": "📏 В наличии: {sizes}",
    "wardrobe_label": "Гардероб — твои страницы",
    "wardrobe_summary": "{shown} из {found} находок, страниц: {pages}",
    "wardrobe_no_sizes": "ℹ️ Я прочитал твои страницы, но у тебя пока нет размеров или списка, поэтому ничего не подходит. Добавь, например: размер свитера M.",
    "note_need": "🎯 Под твой список: {need}",
    "note_no_band": "Для категории «{category}» нет ценовых порогов: показываю, потому что подходит под список",
    "note_favourite": "❤️ Любимый бренд",
    "note_fabric_unknown": "🧶 Состав не указан — проверь на странице",
    "note_memory_low": "📉 Самая низкая цена за {days} дн.",
    "note_memory_above": "на €{gap} выше минимума за {days} дн.",
    "note_memory_thin": "🕒 Истории цен пока мало",
    "note_markdown": "−{pct}% к обычной цене €{usual} здесь ({days} дн.)",
    "note_shop_unmapped": "🚚 Цена с доставкой неизвестна: этого магазина нет в карте каналов",
    "note_landed_unknown": "🚚 Цена с доставкой неизвестна",
    "note_landed_at_least": "🚚 Цена с доставкой неизвестна, не меньше €{amount}",
    "note_plus_unknown": "🚚 ≈€{amount} + неизвестные расходы",
    "page_failed": "⚠️ Не удалось прочитать страницу {n} ({host}): {reason}. Буду пробовать каждый день — /pages показывает её состояние, «убери страницу {n}» прекращает слежение.",
    "page_recovered": "✅ Страница {n} ({host}) снова читается.",
    "page_state_ok": "✅ прочитана {date} · товаров: {count}",
    "page_state_failed": "⚠️ {reason}",
    "page_state_new": "⏳ ещё не прочитана",
    "fail_robots": "robots.txt сайта запрещает автоматическое чтение",
    "fail_robots_unreachable": "не удалось прочитать robots.txt сайта, поэтому страницу читать нельзя",
    "fail_refused_url": "ссылка не ведёт на публичную страницу",
    "fail_redirect_refused": "она перенаправляет не на публичный сайт",
    "fail_too_many_redirects": "слишком много перенаправлений",
    "fail_unresolvable": "сайт не найден",
    "fail_private_address": "сайт теперь указывает на частный адрес",
    "fail_network": "сайт не ответил",
    "fail_blocked": "сайт отказал в автоматическом чтении (HTTP 401/403)",
    "fail_not_found": "страницы больше нет (HTTP 404)",
    "fail_rate_limited": "сайт попросил читать реже (HTTP 429)",
    "fail_server_error": "на сайте ошибка (HTTP 5xx)",
    "fail_http_error": "сайт ответил неожиданным статусом",
    "fail_too_large": "страница слишком большая",
    "fail_budget": "на эту проверку не хватило времени — попробуй позже",
    "fail_unreadable": "не смог разобрать содержимое страницы",
    "fail_not_recognised": "не распознаю страницу: нет товаров с ценами (возможно, они загружаются через JavaScript)",
    "fail_no_prices": "на ней есть ссылки на товары, но нет цен",
    "fail_currency": "цены не в евро или валюта не указана",
    "check_usage": "Используй: /check https://… — скажу, могу ли я прочитать эту страницу.",
    "check_running": "🔎 Проверяю {host}…",
    "check_ok": "✅ Читается: {host}",
    "check_bad": "❌ Не читается: {reason}.",
    "check_platform": "• формат: {platform}",
    "check_products": "• товаров с ценами: {count}, валюта {currency}",
    "check_sizes": "• размеры указаны у {count} из {total}",
    "check_fabric": "• состав указан у {count} из {total}",
    "check_fabric_page": "• состав на странице товара: {answer}",
    "check_yes": "да",
    "check_no": "нет",
    "check_robots": "• robots.txt разрешает",
    "check_watch": "Чтобы следить: следи за {url}",
    "check_watching": "Ты уже следишь за ней (страница {n}).",
    "brand_offer_page": "💡 {brand}: {label}\n{url}",
    "brand_offer_unverified": "(из исследования рынка от {date}; ещё не открывалась вживую — проверь через /check)",
    "brand_offer_move": "Лучший момент: {move}",
    "brand_offer_warning": "⚠️ {brand}: {warning}",
    "brand_offer_webshop": "💡 {brand}: страница распродажи пока не известна. Магазин: {url} — найди там распродажу и пришли: следи за <ссылка>",
    "brand_offer_none": "💡 {brand}: страница распродажи пока не известна. Когда найдёшь, пришли: следи за <ссылка>",
    "btn_watch": "👀 Следить: {label}",
    "toast_watching": "👀 Слежу",
    "cmd_check": "Можешь прочитать эту страницу?",
}

MESSAGES: dict[str, dict[str, str]] = {"en": _EN, "lv": _LV, "ru": _RU}
LANGUAGE_NAMES = {"en": "English", "lv": "latviešu", "ru": "русский"}
# The order of the Telegram command menu.
MENU = (
    "profile", "brands", "sizes", "needs", "pages", "check", "why", "bought", "pause", "resume",
    "mute", "language", "help", "forget",
)


def t(language: str, key: str, /, **values: object) -> str:
    """The sentence ``key`` in ``language`` (English when unknown), with values filled in."""
    catalogue = MESSAGES.get(language if language in LANGUAGES else "en", _EN)
    template = catalogue.get(key) or _EN[key]
    return template.format(**values) if values else template


def pick_language(code: str | None, default: str = "en") -> str:
    """Telegram's language_code → a language the bot speaks."""
    base = (code or "").split("-", 1)[0].casefold()
    if base in LANGUAGES:
        return base
    if base in ("uk", "be", "kk"):  # Russian is the closest the household chat offers
        return "ru"
    return default if default in LANGUAGES else "en"


def commands(language: str) -> list[tuple[str, str]]:
    return [(name, t(language, f"cmd_{name}")) for name in MENU]
