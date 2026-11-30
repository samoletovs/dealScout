"""Handling one Telegram update: a message in plain language, a command, or a button tap.

Every edit is saved immediately and the reply says exactly what changed. A silent edit to
someone's saved profile is indistinguishable from a bug. Edits always apply to the sender's
own profile: nobody can change another member's brands, sizes or needs.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

from dealscout import brandpages

from . import categories, logs
from .access import INVITE_TTL, Access, Identity
from .cards import FEED, CardSender, card_keyboard, header_keyboard, money
from .i18n import LANGUAGE_NAMES, pick_language, t
from .intents import Intent, parse
from .profile import MAX_NEEDS, MAX_PAGES, ListChange, Need, Page, Profile
from .repos import BOUGHT, DOWN, UP, Store
from .settings import Settings, normalise_identity
from .storage import KEY, iso, parse_iso, utc_now
from .telegram import Telegram, TelegramError, message_parts
from .urlguard import Resolver, UrlRejected, validate_page_url
from .wardroberun import check_fetcher, check_page, need_category, page_key, page_status
from .wording import format_date, format_need  # noqa: F401 — also re-exported

_REASONS = {
    "scheme": "reason_scheme", "credentials": "reason_credentials", "port": "reason_port",
    "too_long": "reason_too_long", "unresolvable": "reason_unresolvable",
}
_TOASTS = {UP: "toast_up", DOWN: "toast_down", BOUGHT: "toast_bought"}
_PLATFORMS = {
    "shopify": "Shopify (products.json)", "ld+json": "schema.org product data",
    "tiles": "product tiles", "product page": "a single product page",
}
MAX_BRAND_OFFERS = 4
_VERDICT_CODES = {"u": UP, "d": DOWN, "b": BOUGHT}


def _names(values: list[str] | tuple[str, ...]) -> str:
    return ", ".join(values) if values else "—"


class Bot:
    def __init__(
        self,
        store: Store,
        telegram: Telegram,
        settings: Settings,
        *,
        now: Callable[[], datetime] = utc_now,
        resolver: Resolver | None = None,
        fetcher_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.store = store
        self.telegram = telegram
        self.settings = settings
        self.access = Access(store, settings.admins)
        self._now = now
        self._resolver = resolver
        self._fetcher_factory = fetcher_factory or (lambda: check_fetcher(resolver))
        self.sender = CardSender(store, telegram, now=now, default_language=settings.language)

    # ── plumbing ────────────────────────────────────────────────────
    async def _send(self, chat_id: str, text: str, markup: dict[str, Any] | None = None) -> None:
        parts = message_parts(text)
        for index, part in enumerate(parts):
            last = index == len(parts) - 1
            await self.telegram.send_message(chat_id, part, reply_markup=markup if last else None)

    async def _answer(self, callback_id: str, text: str = "") -> None:
        if not callback_id:
            return
        try:
            await self.telegram.answer_callback(callback_id, text)
        except TelegramError as exc:
            logs.event("callback_answer_failed", logging.WARNING, status=str(exc.status))

    async def handle_update(self, update: dict[str, Any]) -> str:
        kind = "unknown"
        try:
            if isinstance(update.get("callback_query"), dict):
                kind = "callback"
                action = await self._callback(update["callback_query"])
            elif isinstance(update.get("message"), dict):
                kind = "message"
                action = await self._message(update["message"])
            else:
                action = "ignored"
        except Exception as exc:
            logs.event("update_failed", logging.ERROR, kind=kind, error=type(exc).__name__)
            raise
        logs.event("update_handled", kind=kind, action=action)
        return action

    @staticmethod
    def _identity(source: dict[str, Any], chat_id: str) -> Identity:
        sender = source.get("from") or {}
        return Identity(
            chat_id=chat_id,
            username=normalise_identity(sender.get("username")),
            language=str(sender.get("language_code") or ""),
        )

    @staticmethod
    def _private_chat(chat: dict[str, Any]) -> str:
        """The chat id of a private chat, or "" — groups and channels are ignored entirely."""
        chat_id = str(chat.get("id") or "")
        if chat.get("type") != "private" or not KEY.match(chat_id):
            return ""
        return chat_id

    # ── messages ────────────────────────────────────────────────────
    async def _message(self, message: dict[str, Any]) -> str:
        chat_id = self._private_chat(message.get("chat") or {})
        if not chat_id or (message.get("from") or {}).get("is_bot"):
            return "ignored"
        who = self._identity(message, chat_id)
        text = str(message.get("text") or "").strip()
        now = self._now()
        start_code = ""
        pieces = text.split(maxsplit=1)
        if pieces and pieces[0].split("@", 1)[0] == "/start":
            start_code = pieces[1].strip() if len(pieces) > 1 else ""

        admission = self.access.admit(who, start_code, now)
        guess = pick_language(who.language, self.settings.language)
        if admission is None:
            key = "stranger_bad_link" if start_code else "stranger"
            await self._send(chat_id, t(guess, key, chat_id=chat_id))
            logs.event("access_rejected", invite_link=bool(start_code))
            return "stranger"
        if admission.new:
            logs.event("member_joined", how=admission.how)

        profile = self.store.profile(chat_id)
        if profile is None:
            profile = Profile(language=guess)
            self.store.save_profile(chat_id, profile, now)
            await self._send(chat_id, t(profile.language, "welcome"))
            if not text or text.startswith("/start"):
                return "welcome"
        if not text:
            await self._send(chat_id, t(profile.language, "non_text"))
            return "non_text"
        intent = parse(text, now.date())
        return await self._dispatch(who, profile, intent, now)

    async def _dispatch(self, who: Identity, profile: Profile, intent: Intent, now: datetime) -> str:
        chat_id = who.chat_id
        language = profile.language
        action = intent.action
        reply: str | None = None
        markup: dict[str, Any] | None = None
        changed = False

        if action == "start":
            reply = t(language, "welcome_back")
        elif action == "help":
            reply = t(language, "help")
            if self.access.is_admin(who):
                reply += "\n\n" + t(language, "help_admin")
        elif action == "unknown":
            reply = self._unknown(intent, language)
        elif action == "url_hint":
            reply = t(language, "url_hint", url=intent.url)
        elif action == "profile":
            reply = self._profile_text(chat_id, profile)
        elif action in ("brands_list", "avoid_list"):
            reply = t(language, "brands_list", brands=_names(profile.brands), avoid=_names(profile.avoid))
        elif action in ("brands_add", "avoid_add", "brands_remove", "avoid_remove"):
            change = {
                "brands_add": profile.add_brands,
                "avoid_add": profile.add_avoid,
                "brands_remove": profile.remove_brands,
                "avoid_remove": profile.remove_avoid,
            }[action](list(intent.names))
            changed = change.changed
            reply = self._brand_reply(action, change, language)
            if action == "brands_add":
                offer, markup = self._brand_offers(profile, [*change.added, *change.moved])
                if offer:
                    reply += "\n\n" + offer
        elif action == "sizes_list":
            reply = self._sizes_text(profile)
        elif action == "size_set":
            label = categories.label(intent.category, language)
            previous = profile.sizes.get(intent.category)
            if previous == intent.size:
                reply = t(language, "size_same", category=label, size=intent.size)
            else:
                profile.set_size(intent.category, intent.size)
                changed = True
                reply = t(language, "size_set", category=label, size=intent.size)
                if previous:
                    reply += t(language, "size_was", old=previous)
        elif action == "size_clear":
            label = categories.label(intent.category, language)
            if profile.clear_size(intent.category) is None:
                reply = t(language, "size_none", category=label)
            else:
                changed = True
                reply = t(language, "size_cleared", category=label)
        elif action == "needs_list":
            reply = self._needs_text(profile)
        elif action == "need_add" and intent.need is not None:
            need = Need(**{**intent.need.to_dict(), "added": iso(now)})
            number = profile.add_need(need)
            if number is None:
                reply = t(language, "needs_full", max=MAX_NEEDS)
            else:
                changed = True
                reply = t(language, "need_added", n=number, need=format_need(need, language))
                if not need_category(need.item):
                    reply += "\n" + t(language, "need_no_category")
        elif action == "need_remove":
            removed = profile.remove_need(intent.number)
            if removed is None:
                reply = t(language, "need_missing", n=intent.number)
            else:
                changed = True
                reply = t(language, "need_removed", n=intent.number, item=removed.item)
        elif action == "pages_list":
            reply = self._pages_text(profile, self.store.page_states(chat_id))
        elif action == "check":
            reply = await self._check(chat_id, profile, intent.url)
        elif action == "page_add":
            reply, changed = await self._add_page(profile, intent, now)
        elif action == "page_remove":
            removed_page = profile.remove_page(number=intent.number, url=intent.url)
            if removed_page is None:
                reply = t(language, "page_missing")
            else:
                changed = True
                reply = t(language, "page_removed", n=removed_page[0], url=removed_page[1].url)
        elif action in ("pause", "resume"):
            wanted = action == "pause"
            if profile.paused == wanted:
                reply = t(language, "already_paused" if wanted else "already_running")
            else:
                profile.paused = wanted
                changed = True
                reply = t(language, "paused" if wanted else "resumed")
        elif action == "language":
            profile.language = intent.language
            language = intent.language
            changed = True
            reply = t(language, "language_set")
        elif action == "forget":
            reply = t(language, "forget_confirm")
            markup = {"inline_keyboard": [[
                {"text": t(language, "btn_forget_yes"), "callback_data": "f:yes"},
                {"text": t(language, "btn_forget_no"), "callback_data": "f:no"},
            ]]}
        elif action == "why":
            reply = self._why(chat_id, language)
        elif action == "bought_list":
            reply = self._bought(chat_id, language)
        elif action == "mute_list":
            reply = self._feeds_text(profile)
        elif action in ("mute", "unmute"):
            label = str((self.store.feeds().get(intent.feed) or {}).get("label") or intent.feed)
            done = profile.mute(intent.feed) if action == "mute" else profile.unmute(intent.feed)
            changed = done
            if action == "mute":
                reply = t(language, "muted" if done else "mute_already", feed=label, feed_id=intent.feed)
            else:
                reply = t(language, "unmuted" if done else "unmute_already", feed=label)
        elif action in ("invite_link", "invite_cancel", "invite", "revoke", "users"):
            reply = await self._admin(who, intent, language, now)
        else:
            reply = t(language, "unknown")

        if changed:
            self.store.save_profile(chat_id, profile, now)
            logs.event("profile_saved", action=action)
        await self._send(chat_id, reply, markup)
        return action

    # ── replies ─────────────────────────────────────────────────────
    @staticmethod
    def _unknown(intent: Intent, language: str) -> str:
        if intent.error == "size_category":
            names = ", ".join(categories.label(k, language) for k in categories.keys())
            return t(language, "err_size_category", categories=names)
        if intent.error == "command":
            return t(language, "unknown_command")
        if intent.error == "check_usage":
            return t(language, "check_usage")
        if intent.error in ("size_value", "size_one", "need_item", "need_fields", "brands_usage",
                            "avoid_usage", "needs_usage", "pages_usage", "language_usage",
                            "mute_usage", "invite_usage", "revoke_usage"):
            return t(language, f"err_{intent.error}")
        return t(language, "unknown")

    @staticmethod
    def _brand_reply(action: str, change: ListChange, language: str) -> str:
        avoid = action.startswith("avoid")
        lines = []
        if action.endswith("_add"):
            pairs = (
                ("avoid_added" if avoid else "brands_added", change.added),
                ("avoid_moved" if avoid else "brands_moved", change.moved),
                ("avoid_already" if avoid else "brands_already", change.already),
                ("refused", change.refused),
            )
        elif avoid:
            pairs = (("avoid_removed", change.removed), ("not_avoided", change.missing))
        else:
            pairs = (
                ("brands_removed", change.removed),
                ("avoid_removed", change.removed_other),
                ("not_listed", change.missing),
            )
        for key, names in pairs:
            if names:
                lines.append(t(language, key, names=", ".join(names)))
        return "\n".join(lines) or t(language, "unknown")

    def _sizes_text(self, profile: Profile) -> str:
        language = profile.language
        if not profile.sizes:
            return t(language, "sizes_empty")
        lines = [t(language, "sizes_head")]
        for key in categories.keys():
            if key in profile.sizes:
                lines.append(f"• {categories.label(key, language)}: {profile.sizes[key]}")
        return "\n".join(lines)

    @staticmethod
    def _needs_text(profile: Profile, note: bool = True) -> str:
        language = profile.language
        if not profile.needs:
            return t(language, "needs_empty")
        lines = [t(language, "needs_head")]
        lines += [f"{i}. {format_need(need, language)}" for i, need in enumerate(profile.needs, 1)]
        if note:
            lines.append(t(language, "wardrobe_note"))
        return "\n".join(lines)

    @staticmethod
    def _pages_text(profile: Profile, states: dict[str, dict[str, Any]], note: bool = True) -> str:
        language = profile.language
        if not profile.pages:
            return t(language, "pages_empty")
        lines = [t(language, "pages_head")]
        for i, page in enumerate(profile.pages, 1):
            lines.append(f"{i}. {page.url}" + (f" — {page.note}" if page.note else ""))
            lines.append(f"   {page_status(states.get(page_key(page.url)), language)}")
        if note:
            lines.append(t(language, "wardrobe_note"))
        return "\n".join(lines)

    async def _add_page(self, profile: Profile, intent: Intent, now: datetime) -> tuple[str, bool]:
        language = profile.language
        try:
            url = await validate_page_url(intent.url, self._resolver)
        except UrlRejected as exc:
            reason = t(language, _REASONS.get(exc.reason, "reason_public"))
            logs.event("page_rejected", reason=exc.reason)
            return t(language, "page_rejected", reason=reason), False
        status, number = profile.add_page(Page(url=url, note=intent.note, added=iso(now)))
        if status == "full":
            return t(language, "pages_full", max=MAX_PAGES), False
        if status == "already":
            return t(language, "page_already", n=number, url=url), False
        return t(language, "page_added", n=number, url=url) + "\n" + t(language, "wardrobe_note"), True

    @staticmethod
    def _brand_offers(profile: Profile, names: list[str]) -> tuple[str, dict[str, Any] | None]:
        """Known sale pages, buying moves and red flags for brands just added, with Watch buttons."""
        language = profile.language
        lines: list[str] = []
        buttons: list[list[dict[str, str]]] = []
        offered = 0
        for name in names:
            brand = brandpages.find(name)
            if brand is None or offered >= MAX_BRAND_OFFERS:
                continue
            offered += 1
            if brand.warning:
                lines.append(t(language, "brand_offer_warning", brand=brand.brand, warning=brand.warning))
            fresh = [(i, page) for i, page in enumerate(brand.pages) if profile.page_index(page.url) < 0]
            for index, page in fresh[:2]:
                lines.append(t(language, "brand_offer_page", brand=brand.brand, label=page.label or page.kind,
                               url=page.url))
                buttons.append([{"text": t(language, "btn_watch", label=brand.brand)[:60],
                                 "callback_data": f"w:{brand.id}:{index}"}])
            if fresh and not brand.live_verified:
                lines.append(t(language, "brand_offer_unverified",
                               date=format_date(brand.provenance.last_verified.isoformat(), language)))
            if not brand.pages:
                key = "brand_offer_webshop" if brand.webshop else "brand_offer_none"
                lines.append(t(language, key, brand=brand.brand, url=brand.webshop))
            if brand.move:
                lines.append(t(language, "brand_offer_move", move=brand.move))
        markup = {"inline_keyboard": buttons} if buttons else None
        return "\n".join(lines), markup

    async def _check(self, chat_id: str, profile: Profile, url: str) -> str:
        """Read a page live, as the wardrobe run would, and say whether it can be read and why."""
        language = profile.language
        try:
            url = await validate_page_url(url, self._resolver)
        except UrlRejected as exc:
            reason = t(language, _REASONS.get(exc.reason, "reason_public"))
            logs.event("check_refused", reason=exc.reason)
            return t(language, "check_bad", reason=reason)
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        await self._send(chat_id, t(language, "check_running", host=host))
        report = await check_page(self._fetcher_factory(), url)
        platform = (report.platform or "none").replace("+", "_").replace(" ", "_")
        logs.event("page_checked", ok=report.ok, reason=report.reason or "none", platform=platform)
        if not report.ok:
            return t(language, "check_bad", reason=t(language, f"fail_{report.reason}"))
        lines = [
            t(language, "check_ok", host=host),
            t(language, "check_platform", platform=_PLATFORMS.get(report.platform, report.platform)),
            t(language, "check_products", count=report.products, currency=report.currency),
            t(language, "check_sizes", count=report.sized, total=report.products),
            t(language, "check_fabric", count=report.fabric, total=report.products),
        ]
        if report.fabric_on_page is not None:
            answer = t(language, "check_yes" if report.fabric_on_page else "check_no")
            lines.append(t(language, "check_fabric_page", answer=answer))
        lines.append(t(language, "check_robots"))
        number = profile.page_index(url) + 1
        lines.append(t(language, "check_watching", n=number) if number else t(language, "check_watch", url=url))
        return "\n".join(lines)

    def _ratings(self, chat_id: str) -> dict[str, int]:
        counts = {UP: 0, DOWN: 0, BOUGHT: 0}
        for (member, _), entry in self.store.current_verdicts().items():
            if member == chat_id and entry.get("verdict") in counts:
                counts[str(entry["verdict"])] += 1
        return counts

    def _profile_text(self, chat_id: str, profile: Profile) -> str:
        language = profile.language
        sizes = " · ".join(
            f"{categories.label(k, language)} {profile.sizes[k]}"
            for k in categories.keys() if k in profile.sizes
        )
        lines = [
            t(language, "profile_head"),
            t(language, "brands_list", brands=_names(profile.brands), avoid=_names(profile.avoid)),
            f"📏 {sizes or '—'}",
        ]
        lines.append(self._needs_text(profile, note=False))
        lines.append(self._pages_text(profile, self.store.page_states(chat_id), note=False))
        remembered = len(self.store.prices(chat_id))
        if remembered:
            lines.append(t(language, "profile_prices", n=remembered))
        if profile.muted:
            lines.append(t(language, "profile_muted", feeds=", ".join(profile.muted)))
        if profile.paused:
            lines.append(t(language, "profile_paused"))
        counts = self._ratings(chat_id)
        lines.append(t(language, "profile_ratings", up=counts[UP], down=counts[DOWN], bought=counts[BOUGHT]))
        lines.append(t(language, "profile_language", language=LANGUAGE_NAMES[language]))
        lines.append(t(language, "wardrobe_note"))
        lines.append(t(language, "profile_footer"))
        return "\n".join(lines)

    def _why(self, chat_id: str, language: str) -> str:
        card = self.store.latest_card(chat_id)
        if card is None:
            return t(language, "why_none")
        reasons = [
            t(language, f"band_{card['band']}") if card.get("band") else "",
            t(language, f"change_{card['change']}") if card.get("change") else "",
            *[str(n) for n in card.get("notes") or []],
        ]
        sent = parse_iso(str(card.get("sent_at") or ""))
        return t(
            language, "why",
            title=card.get("title") or "—",
            feed=card.get("feed_label") or card.get("feed") or "—",
            date=format_date(sent.date().isoformat(), language) if sent else "—",
            reasons=" · ".join(r for r in reasons if r) or "—",
            url=card.get("url") or "",
        )

    def _bought(self, chat_id: str, language: str) -> str:
        bought = sorted(
            (entry for (member, _), entry in self.store.current_verdicts().items()
             if member == chat_id and entry.get("verdict") == BOUGHT),
            key=lambda e: str(e.get("at") or ""), reverse=True,
        )
        if not bought:
            return t(language, "bought_none")
        lines = [t(language, "bought_head")]
        for entry in bought[:30]:
            when = parse_iso(str(entry.get("at") or ""))
            price = entry.get("price")
            money_text = money(float(price), str(entry.get("currency") or "EUR")) if price else ""
            stamp = format_date(when.date().isoformat(), language) if when else ""
            lines.append(" · ".join(x for x in (stamp, str(entry.get("title") or ""), money_text) if x))
            lines.append(str(entry.get("url") or ""))
        return "\n".join(lines)

    def _feeds_text(self, profile: Profile) -> str:
        language = profile.language
        feeds = self.store.feeds()
        if not feeds:
            return t(language, "feeds_empty")
        lines = [t(language, "feeds_head")]
        for feed, data in sorted(feeds.items()):
            mark = "🔕" if feed in profile.muted else "🔔"
            lines.append(f"{mark} {feed} — {data.get('label') or feed}")
        lines.append(t(language, "feeds_hint"))
        return "\n".join(lines)

    # ── admin ───────────────────────────────────────────────────────
    async def _admin(self, who: Identity, intent: Intent, language: str, now: datetime) -> str:
        if not self.access.is_admin(who):
            logs.event("admin_refused", action=intent.action)
            return t(language, "admin_only")
        if intent.action == "users":
            return self._users_text(language, now)
        if intent.action == "invite_cancel":
            dropped = self.store.drop_codes(now)
            logs.event("invite_links_cancelled", count=dropped)
            return t(language, "links_cancelled", n=dropped) if dropped else t(language, "links_none")
        if intent.action == "invite_link":
            try:
                me = await self.telegram.get_me()
            except TelegramError:
                me = {}
            username = str(me.get("username") or "")
            if not username:
                return t(language, "invite_no_link")
            code = self.access.create_link_code(who.chat_id, now)
            logs.event("invite_link_created")
            return t(language, "invite_link", hours=int(INVITE_TTL.total_seconds() // 3600),
                     link=f"https://t.me/{username}?start={code}")
        target = intent.target
        shown = target if target.lstrip("-").isdigit() else f"@{target}"
        if intent.action == "invite":
            result = self.access.invite(target, who.chat_id, now)
            logs.event("invite_created", result=result)
            return t(language, "invite_added" if result == "added" else "invite_already", who=shown)
        result = self.access.revoke(target)
        logs.event("access_revoked", result=result)
        key = {
            "admin": "revoke_admin", "member": "revoke_member", "invite": "revoke_invite",
            "handle_missing": "revoke_handle_missing",
        }
        reply = t(language, key.get(result, "revoke_missing"), who=shown)
        if result != "member":
            return reply
        # Anything that could let them straight back in is closed or named. One-time links
        # are not tied to a person, so a revoke cancels them all and says so.
        dropped = self.store.drop_codes(now)
        if dropped:
            reply += "\n" + t(language, "revoke_links", n=dropped)
        pending = sorted(self.store.invites())
        if pending:
            names = ", ".join(n if n.lstrip("-").isdigit() else f"@{n}" for n in pending)
            reply += "\n" + t(language, "revoke_pending", names=names)
        return reply

    def _users_text(self, language: str, now: datetime) -> str:
        lines = [t(language, "users_head")]
        for member in sorted(self.access.members(), key=lambda m: m.joined):
            mark = "👑" if self.access.is_admin_id(member.chat_id) else "👤"
            joined = parse_iso(member.joined)
            when = format_date(joined.date().isoformat(), language) if joined else ""
            via = t(language, f"via_{member.via}") if member.via in ("admin", "link", "handle", "id") else member.via
            lines.append(" · ".join(x for x in (f"{mark} {member.chat_id}", via, when) if x))
        invites = [n if n.lstrip("-").isdigit() else f"@{n}" for n in sorted(self.store.invites())]
        if invites:
            lines.append(t(language, "users_invites", names=", ".join(invites)))
        codes = self.store.active_codes(now)
        if codes:
            lines.append(t(language, "users_codes", n=codes))
        return "\n".join(lines)

    # ── button taps ─────────────────────────────────────────────────
    async def _callback(self, callback: dict[str, Any]) -> str:
        callback_id = str(callback.get("id") or "")
        message = callback.get("message") or {}
        chat_id = self._private_chat(message.get("chat") or {})
        if not chat_id:
            await self._answer(callback_id)
            return "ignored"
        who = self._identity(callback, chat_id)
        if self.store.member(chat_id) is None and not self.access.is_admin(who):
            await self._answer(callback_id)
            logs.event("access_rejected", invite_link=False)
            return "stranger"
        profile = self.store.profile(chat_id) or Profile(
            language=pick_language(who.language, self.settings.language)
        )
        language = profile.language
        data = str(callback.get("data") or "")
        kind, _, rest = data.partition(":")
        message_id = message.get("message_id")
        now = self._now()

        if kind == "c":
            code, _, key = rest.partition(":")
            verdict = _VERDICT_CODES.get(code)
            if verdict is None or not KEY.match(key):
                await self._answer(callback_id)
                return "ignored"
            return await self._tap(chat_id, key, verdict, message_id, language, callback_id, now)
        if kind == "m" and FEED.match(rest):
            feed = rest
            if feed in profile.muted:
                profile.unmute(feed)
                toast, muted = "toast_unmuted", False
            else:
                profile.mute(feed)
                toast, muted = "toast_muted", True
            self.store.save_profile(chat_id, profile, now)
            await self._answer(callback_id, t(language, toast))
            await self._edit_markup(chat_id, message_id, header_keyboard(feed, language, muted=muted))
            return "mute" if muted else "unmute"
        if kind == "w":
            brand_id, _, index = rest.partition(":")
            brand = next((b for b in brandpages.load() if b.id == brand_id), None)
            page = brand.pages[int(index)] if brand and index.isdigit() and int(index) < len(brand.pages) else None
            if page is None:
                await self._answer(callback_id)
                return "ignored"
            reply, changed = await self._add_page(
                profile, Intent("page_add", url=page.url, note=f"{brand.brand} · {page.kind}"), now
            )
            if changed:
                self.store.save_profile(chat_id, profile, now)
                logs.event("profile_saved", action="page_add")
            await self._answer(callback_id, t(language, "toast_watching") if changed else "")
            await self._send(chat_id, reply)
            return "page_add"
        if kind == "f" and rest in ("yes", "no"):
            await self._answer(callback_id)
            await self._edit_markup(chat_id, message_id, {"inline_keyboard": []})
            if rest == "no":
                await self._send(chat_id, t(language, "forget_cancelled"))
                return "forget_cancelled"
            deleted = self.store.forget(chat_id)
            logs.event("member_data_deleted", rows=deleted)
            await self._send(chat_id, t(language, "forget_done"))
            return "forget"
        await self._answer(callback_id)
        return "ignored"

    async def _tap(
        self, chat_id: str, key: str, verdict: str, message_id: Any, language: str,
        callback_id: str, now: datetime,
    ) -> str:
        card = self.store.card(chat_id, key)
        if card is None:
            await self._answer(callback_id, t(language, "toast_gone"))
            return "expired"
        self.store.add_ledger(chat_id, {
            "verdict": verdict,
            "card_key": key,
            "feed": card.get("feed", ""),
            "origin": card.get("origin", "engine"),
            "url": card.get("url", ""),
            "title": card.get("title", ""),
            "price": card.get("price"),
            "currency": card.get("currency", "EUR"),
        }, now)
        self.store.set_card_verdict(chat_id, key, verdict)
        logs.event("card_rated", verdict=verdict)
        await self._answer(callback_id, t(language, _TOASTS[verdict]))
        await self._edit_markup(chat_id, message_id, card_keyboard(key, language, chosen=verdict))
        return "tap"

    async def _edit_markup(self, chat_id: str, message_id: Any, markup: dict[str, Any]) -> None:
        if not isinstance(message_id, int):
            return
        try:
            await self.telegram.edit_reply_markup(chat_id, message_id, markup)
        except TelegramError as exc:
            logs.event("markup_edit_failed", logging.WARNING, status=str(exc.status))
