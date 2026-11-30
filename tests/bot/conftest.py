"""Make ``bot/`` importable the way the Functions runtime sees it (its root is ``bot/``).

Only a path tweak and fixtures live here: ``pytest_plugins`` belongs to the root conftest.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BOT_DIR = Path(__file__).resolve().parents[2] / "bot"
if str(BOT_DIR) not in sys.path:
    sys.path.insert(0, str(BOT_DIR))

from botfakes import Clock, FakeTelegram, public_resolver  # noqa: E402
from dealbot.bot import Bot  # noqa: E402
from dealbot.repos import Store  # noqa: E402
from dealbot.settings import Settings  # noqa: E402
from dealbot.storage import SqliteBackend  # noqa: E402

OWNER = "1001"
WIFE = "1002"
STRANGER = "1999"


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def store() -> Store:
    return Store(SqliteBackend(":memory:"))


@pytest.fixture
def telegram() -> FakeTelegram:
    return FakeTelegram()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        bot_token="123456:test-token",
        webhook_secret="w" * 40,
        engine_token="e" * 40,
        admins=(OWNER,),
    )


@pytest.fixture
def bot(store, telegram, settings, clock) -> Bot:
    return Bot(store, telegram, settings, now=clock, resolver=public_resolver)
