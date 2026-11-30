"""The local tool refuses unsafe setups before it talks to Telegram."""

from __future__ import annotations

import manage
import pytest


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    monkeypatch.setattr(manage, "load_env_file", lambda: [])
    for name in ("TELEGRAM_BOT_TOKEN", "DEALBOT_WEBHOOK_SECRET", "DEALBOT_ENGINE_TOKEN", "DEALBOT_ADMINS"):
        monkeypatch.delenv(name, raising=False)


def test_webhook_refuses_without_a_strong_secret(monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:fake")
    monkeypatch.setenv("DEALBOT_WEBHOOK_SECRET", "short")

    assert manage.main(["webhook", "https://example.com/api/telegram"]) == 2
    assert "Refusing" in capsys.readouterr().out


def test_webhook_refuses_a_plain_http_url(monkeypatch, capsys):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "1:fake")
    monkeypatch.setenv("DEALBOT_WEBHOOK_SECRET", "s" * 40)

    assert manage.main(["webhook", "http://example.com/api/telegram"]) == 2
    assert "https://" in capsys.readouterr().out


def test_doctor_and_poll_need_a_bot_token(capsys):
    assert manage.main(["doctor"]) == 2
    assert manage.main(["poll"]) == 2
    assert "TELEGRAM_BOT_TOKEN" in capsys.readouterr().out
