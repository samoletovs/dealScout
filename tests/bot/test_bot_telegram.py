"""The Telegram client keeps its token out of errors and paces itself."""

from __future__ import annotations

import aiohttp
import pytest
from botfakes import run
from dealbot.telegram import Telegram, TelegramError, message_parts

TOKEN = "123456:SECRET-TOKEN-VALUE"


class _Response:
    def __init__(self, status, payload):
        self.status = status
        self._payload = payload

    async def json(self, content_type=None):
        return self._payload

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _Session:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def post(self, url, json=None, timeout=None):
        self.calls.append((url, json))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_a_network_error_never_carries_the_token():
    session = _Session(aiohttp.ClientConnectionError(f"cannot reach https://api.telegram.org/bot{TOKEN}/sendMessage"))
    telegram = Telegram(TOKEN, session=session, sleep=_no_sleep)

    with pytest.raises(TelegramError) as error:
        run(telegram.send_message("1001", "hi"))

    assert TOKEN not in str(error.value) and TOKEN not in repr(error.value)
    assert error.value.__cause__ is None and error.value.__context__ is None


async def _no_sleep(_seconds):
    return None


def test_a_short_rate_limit_is_waited_out_once():
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    session = _Session(
        _Response(429, {"ok": False, "error_code": 429, "parameters": {"retry_after": 2}}),
        _Response(200, {"ok": True, "result": {"message_id": 7}}),
    )
    telegram = Telegram(TOKEN, session=session, sleep=sleep, monotonic=lambda: 1000.0)

    assert run(telegram.send_message("1001", "hi")) == {"message_id": 7}
    assert 2 in waits


def test_api_errors_report_the_code_only():
    session = _Session(_Response(403, {"ok": False, "error_code": 403, "description": "Forbidden: bot was blocked"}))

    with pytest.raises(TelegramError) as error:
        run(Telegram(TOKEN, session=session, sleep=_no_sleep).send_message("1001", "hi"))

    assert error.value.status == 403 and "blocked" not in str(error.value)


def test_messages_are_plain_text_without_link_previews_unless_asked():
    session = _Session(_Response(200, {"ok": True, "result": {}}), _Response(200, {"ok": True, "result": {}}))
    telegram = Telegram(TOKEN, session=session, sleep=_no_sleep)

    run(telegram.send_message("1001", "*not markdown*"))
    run(telegram.send_message("1002", "card", preview_url="https://shop.example.com/x"))

    first, second = session.calls[0][1], session.calls[1][1]
    assert "parse_mode" not in first and first["link_preview_options"] == {"is_disabled": True}
    assert second["link_preview_options"]["url"] == "https://shop.example.com/x"


def test_long_text_is_split_on_line_boundaries():
    text = "\n".join(f"line {i} " + "x" * 90 for i in range(100))

    parts = message_parts(text, limit=1000)

    assert all(len(p) <= 1000 for p in parts)
    assert "\n".join(parts) == text
