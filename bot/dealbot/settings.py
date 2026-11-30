"""Settings, read from the environment at request time.

On Azure every value is a Function App setting; locally ``manage.py`` loads a git-ignored
``bot/.env`` first. A real environment variable always wins over ``.env``, so a stray file in a
deployment package can never override the platform's configuration.

Nobody is hardcoded: who may administer the bot comes from ``DEALBOT_ADMINS``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("dealbot.settings")

BOT_DIR = Path(__file__).resolve().parent.parent
LANGUAGES = ("en", "lv", "ru")
# Shared secrets shorter than this are refused: the webhook and the engine API both sit on a
# public URL, and a short secret is a guessable one. `secrets.token_urlsafe(32)` gives 43.
MIN_SECRET_CHARS = 32


def normalise_identity(value: object) -> str:
    """A chat id or @handle in canonical form: no '@', no spaces, casefolded."""
    text = str(value or "").strip()
    if text.startswith("@"):
        text = text[1:]
    return text.casefold()


def parse_identities(raw: str | None) -> tuple[str, ...]:
    """Split a comma/semicolon/space separated setting into canonical ids and handles."""
    if not raw:
        return ()
    parts = str(raw).replace(";", ",").replace(" ", ",").split(",")
    seen: dict[str, None] = {}
    for part in parts:
        key = normalise_identity(part)
        if key:
            seen.setdefault(key, None)
    return tuple(seen)


@dataclass(frozen=True)
class Settings:
    """Everything configurable, with safe empty defaults (empty = that feature refuses to run)."""

    bot_token: str = ""
    webhook_secret: str = ""
    engine_token: str = ""
    admins: tuple[str, ...] = ()
    table_url: str = ""
    table_connection: str = ""
    table_prefix: str = ""
    db_path: str = ""
    language: str = "en"
    # The engine config whose quality bar and price bands the wardrobe run applies. Empty:
    # the config.example.yaml shipped beside the engine in the package.
    engine_config: str = ""

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        language = (env.get("DEALBOT_LANG") or "en").strip().lower()
        return cls(
            bot_token=(env.get("TELEGRAM_BOT_TOKEN") or "").strip(),
            webhook_secret=(env.get("DEALBOT_WEBHOOK_SECRET") or "").strip(),
            engine_token=(env.get("DEALBOT_ENGINE_TOKEN") or "").strip(),
            admins=parse_identities(env.get("DEALBOT_ADMINS")),
            table_url=(env.get("DEALBOT_TABLE_URL") or "").strip(),
            table_connection=(env.get("DEALBOT_TABLE_CONNECTION") or "").strip(),
            table_prefix=(env.get("DEALBOT_TABLE_PREFIX") or "").strip(),
            db_path=(env.get("DEALBOT_DB") or "").strip(),
            language=language if language in LANGUAGES else "en",
            engine_config=(env.get("DEALBOT_ENGINE_CONFIG") or "").strip(),
        )


def parse_env_file(text: str) -> dict[str, str]:
    """``KEY=value`` lines, tolerating comments, blank lines, ``export`` and quotes."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key] = value
    return values


def load_env_file(path: Path | None = None) -> list[str]:
    """Load ``bot/.env`` into the environment; returns the names applied (never the values)."""
    target = path or BOT_DIR / ".env"
    if not target.is_file():
        return []
    try:
        text = target.read_text(encoding="utf-8")
    except OSError as exc:
        logger.warning("could not read %s: %s", target.name, type(exc).__name__)
        return []
    applied = []
    for key, value in parse_env_file(text).items():
        if key in os.environ:
            continue
        os.environ[key] = value
        applied.append(key)
    return sorted(applied)
