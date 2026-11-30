"""dealScout household bot — local tools.

    python bot/manage.py doctor                 check token, webhook, admins, engine API
    python bot/manage.py webhook <https URL>    register the webhook (+ EN/LV/RU command menus)
    python bot/manage.py webhook --delete       remove it (e.g. before local polling)
    python bot/manage.py poll [--serve 8080]    run the whole bot locally on SQLite

Settings come from the environment, or from a git-ignored ``bot/.env`` (see ``.env.example``);
a real environment variable always wins. Nothing here prints a token or a secret.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dealbot import logs  # noqa: E402
from dealbot.bot import Bot  # noqa: E402
from dealbot.i18n import commands  # noqa: E402
from dealbot.repos import open_store  # noqa: E402
from dealbot.settings import LANGUAGES, MIN_SECRET_CHARS, Settings, load_env_file  # noqa: E402
from dealbot.telegram import Telegram, TelegramError  # noqa: E402

log = logging.getLogger("dealbot.manage")


def _ok(flag: bool) -> str:
    return "ok  " if flag else "FIX "


async def doctor(settings: Settings) -> int:
    problems = 0
    if not settings.bot_token:
        print("FIX  TELEGRAM_BOT_TOKEN is not set — create the bot with @BotFather first.")
        return 2
    async with Telegram(settings.bot_token) as telegram:
        try:
            me = await telegram.get_me()
            print(f"ok   bot token works: @{me.get('username')} ({me.get('first_name')})")
        except TelegramError as exc:
            print(f"FIX  Telegram refused the token: {exc}")
            return 2
        try:
            info = await telegram.webhook_info()
        except TelegramError as exc:
            info = {}
            print(f"FIX  could not read the webhook state: {exc}")
            problems += 1
        url = str(info.get("url") or "")
        print(f"{_ok(bool(url))} webhook: {url or 'not registered (fine for local polling)'}")
        if info.get("last_error_message"):
            print(f"FIX  Telegram's last webhook error: {info.get('last_error_message')}")
            problems += 1
        if info.get("pending_update_count"):
            print(f"     pending updates: {info.get('pending_update_count')}")
    strong = len(settings.webhook_secret) >= MIN_SECRET_CHARS
    print(f"{_ok(strong)} DEALBOT_WEBHOOK_SECRET {'set' if strong else 'missing or shorter than 32 characters'}")
    engine = len(settings.engine_token) >= MIN_SECRET_CHARS
    print(f"{_ok(engine)} DEALBOT_ENGINE_TOKEN {'set' if engine else 'missing or shorter than 32 characters'}")
    print(f"{_ok(bool(settings.admins))} DEALBOT_ADMINS: {len(settings.admins)} configured")
    problems += (not strong) + (not engine) + (not settings.admins)

    api = os.environ.get("DEALSCOUT_BOT_URL", "").rstrip("/")
    token = os.environ.get("DEALSCOUT_BOT_ENGINE_TOKEN", "")
    if api and token:
        import aiohttp

        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    f"{api}/feedback", params={"since": "2100-01-01T00:00:00Z"},
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as response:
                    status = response.status
        except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
            status = type(exc).__name__
        print(f"{_ok(status == 200)} engine API answered: {status}")
        problems += status != 200
    else:
        print("     engine API not checked (set DEALSCOUT_BOT_URL and DEALSCOUT_BOT_ENGINE_TOKEN to check it)")
    return 1 if problems else 0


async def webhook(settings: Settings, url: str, delete: bool) -> int:
    if not settings.bot_token:
        print("TELEGRAM_BOT_TOKEN is not set.")
        return 2
    async with Telegram(settings.bot_token) as telegram:
        try:
            if delete:
                await telegram.delete_webhook()
                print("Webhook removed — local polling can be used now.")
                return 0
            if len(settings.webhook_secret) < MIN_SECRET_CHARS:
                print("DEALBOT_WEBHOOK_SECRET is missing or shorter than 32 characters. Refusing to "
                      "register a webhook that would accept forged updates.")
                return 2
            if not url.startswith("https://"):
                print("The webhook URL must start with https://")
                return 2
            await telegram.set_webhook(url, settings.webhook_secret)
            for language in LANGUAGES:
                await telegram.set_commands(commands(language), language="" if language == "en" else language)
            print(f"Webhook registered: {url}")
            print("Command menus set for English (default), Latvian and Russian.")
            return 0
        except TelegramError as exc:
            print(f"Telegram refused the call: {exc}")
            return 1


async def poll(settings: Settings, force: bool, serve: int) -> int:
    if not settings.bot_token:
        print("TELEGRAM_BOT_TOKEN is not set. Create the bot with @BotFather first.")
        return 2
    store = open_store(settings)
    async with Telegram(settings.bot_token) as telegram:
        info = await telegram.webhook_info()
        registered = str(info.get("url") or "")
        if registered and not force:
            # Clearing a deployed app's webhook silently takes it offline, so this refuses.
            print(f"A webhook is registered ({registered}). Polling would disable it.")
            print("Use --force to take over locally, then re-run `manage.py webhook <url>` after.")
            return 3
        if registered:
            await telegram.delete_webhook()
        runner = None
        if serve:
            from aiohttp import web
            from dealbot.localserver import make_app

            runner = web.AppRunner(make_app(settings, store, telegram))
            await runner.setup()
            await web.TCPSite(runner, "127.0.0.1", serve).start()
            print(f"Engine API: http://127.0.0.1:{serve}/api/engine (DEALSCOUT_BOT_URL)")
        print("Listening. Ctrl+C to stop.")
        bot = Bot(store, telegram, settings)
        offset = 0
        try:
            while True:
                try:
                    updates = await telegram.get_updates(offset)
                except TelegramError as exc:
                    log.warning("getUpdates failed (%s) — retrying in 10 s", exc.status)
                    await asyncio.sleep(10)
                    continue
                for update in updates:
                    offset = max(offset, int(update.get("update_id", 0)) + 1)
                    try:
                        await bot.handle_update(update)
                    except Exception:  # noqa: BLE001 — one bad update must not stop the loop
                        pass
        finally:
            if runner is not None:
                await runner.cleanup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python bot/manage.py", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("doctor", help="check configuration against Telegram and the engine API")
    hook = sub.add_parser("webhook", help="register or delete the Telegram webhook")
    hook.add_argument("url", nargs="?", default="")
    hook.add_argument("--delete", action="store_true")
    run = sub.add_parser("poll", help="run the bot locally with long polling and SQLite")
    run.add_argument("--force", action="store_true", help="take over from a registered webhook")
    run.add_argument("--serve", type=int, default=0, metavar="PORT",
                     help="also serve the engine API on 127.0.0.1:PORT")
    args = parser.parse_args(argv)

    load_env_file()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logs.quiet_third_party_loggers()
    settings = Settings.from_env()
    if args.command == "doctor":
        return asyncio.run(doctor(settings))
    if args.command == "webhook":
        if not args.delete and not args.url:
            parser.error("give the webhook URL, or --delete")
        return asyncio.run(webhook(settings, args.url, args.delete))
    try:
        return asyncio.run(poll(settings, args.force, args.serve))
    except KeyboardInterrupt:
        print("stopped")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
