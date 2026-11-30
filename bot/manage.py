"""dealScout household bot — local tools.

    python bot/manage.py doctor                 check token, webhook, admins, engine API
    python bot/manage.py webhook <https URL>    register the webhook (+ EN/LV/RU command menus)
    python bot/manage.py webhook --delete       remove it (e.g. before local polling)
    python bot/manage.py poll [--serve 8080]    run the whole bot locally on SQLite
    python bot/manage.py wardrobe               run the wardrobe once now (local storage)
    python bot/manage.py package [DIR]          stage the Functions app with the engine

Settings come from the environment, or from a git-ignored ``bot/.env`` (see ``.env.example``);
a real environment variable always wins. Nothing here prints a token or a secret.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import shutil
import sys
from pathlib import Path

BOT = Path(__file__).resolve().parent
REPO = BOT.parent
sys.path.insert(0, str(BOT))
if (REPO / "dealscout").is_dir() and str(REPO) not in sys.path:
    sys.path.insert(1, str(REPO))  # the engine, when run from a clone of the repository

from dealbot import logs  # noqa: E402
from dealbot.bot import Bot  # noqa: E402
from dealbot.i18n import commands  # noqa: E402
from dealbot.repos import open_store  # noqa: E402
from dealbot.settings import LANGUAGES, MIN_SECRET_CHARS, Settings, load_env_file  # noqa: E402
from dealbot.telegram import Telegram, TelegramError  # noqa: E402

log = logging.getLogger("dealbot.manage")

DEFAULT_BUILD = REPO / "build" / "dealbot-app"
# What the Functions package holds: the app, its code, and the engine it imports. An allowlist,
# so a local .env, SQLite state or anything else in bot/ can never be shipped by accident.
APP_FILES = ("function_app.py", "host.json", "requirements.txt")
PACKAGE_MARKER = ".dealbot-package"
PACKAGE_IGNORE = """.dealbot-package
__pycache__/
*.pyc
.venv/
.env
.env.*
local.settings.json
*.sqlite
*.sqlite-*
"""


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


def package(out: Path) -> int:
    """Stage bot/ and the engine (dealscout/, data/, config.example.yaml) as one Functions app."""
    target = out.resolve()
    if target == REPO or target in REPO.parents or target == BOT or BOT in target.parents:
        print("Choose an output directory outside bot/, and not the repository or above it.")
        return 2
    if target.exists():
        if not (target / PACKAGE_MARKER).is_file():
            print(f"{target} exists and was not staged by this command. Choose another directory.")
            return 2
        shutil.rmtree(target)
    target.mkdir(parents=True)
    (target / PACKAGE_MARKER).write_text("staged by python bot/manage.py package\n", encoding="utf-8")
    out = target
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", "*.sqlite", "*.sqlite-*", ".env", ".env.*")
    for name in APP_FILES:
        shutil.copy2(BOT / name, out / name)
    (out / ".funcignore").write_text(PACKAGE_IGNORE, encoding="utf-8")
    shutil.copytree(BOT / "dealbot", out / "dealbot", ignore=skip)
    shutil.copytree(REPO / "dealscout", out / "dealscout", ignore=skip)
    shutil.copytree(REPO / "data", out / "data", ignore=skip)
    shutil.copy2(REPO / "config.example.yaml", out / "config.example.yaml")
    print(f"Staged the Functions app in {out}")
    print(f'Publish it with:  (cd "{out}" && func azure functionapp publish "$APP" --python --build remote)')
    return 0


async def wardrobe(settings: Settings) -> int:
    """One wardrobe run now, against the configured storage. Prints counts only."""
    from dealbot.wardroberun import load_rules, run_wardrobe

    if not settings.bot_token:
        print("TELEGRAM_BOT_TOKEN is not set.")
        return 2
    store = open_store(settings)
    rules = load_rules(settings)
    async with Telegram(settings.bot_token) as telegram:
        report = await run_wardrobe(store, telegram, rules=rules, default_language=settings.language)
    print(
        f"members {report.members} · pages {report.pages}: read {report.read}, failed "
        f"{report.failed}, left for later {report.deferred} · reported {report.reported} · "
        f"cards {report.cards}, sent {report.sent} · requests {report.requests}"
    )
    return 0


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
    sub.add_parser("wardrobe", help="run the wardrobe once now (needs the bot token)")
    stage = sub.add_parser("package", help="stage the Functions app with the engine for publishing")
    stage.add_argument("out", nargs="?", default=str(DEFAULT_BUILD))
    args = parser.parse_args(argv)
    if args.command == "package":
        return package(Path(args.out))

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
    if args.command == "wardrobe":
        return asyncio.run(wardrobe(settings))
    try:
        return asyncio.run(poll(settings, args.force, args.serve))
    except KeyboardInterrupt:
        print("stopped")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
