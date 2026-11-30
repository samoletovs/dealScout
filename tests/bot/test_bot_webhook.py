"""Webhook authentication and the Azure Functions adapter."""

from __future__ import annotations

import json

import azure.functions as func
import pytest
from botfakes import public_resolver, run, text
from conftest import OWNER
from dealbot.webhook import SECRET_HEADER, check_webhook_secret, handle_telegram

SECRET = "w" * 40


@pytest.mark.parametrize(
    ("configured", "provided", "status"),
    [("", SECRET, 503), ("short", "short", 503), (SECRET, "", 403), (SECRET, "x" * 40, 403), (SECRET, SECRET, 0)],
)
def test_the_webhook_secret_fails_closed(configured, provided, status):
    assert check_webhook_secret(configured, provided) == status


def _call(settings, store, telegram, clock, body, secret=SECRET):
    headers = {SECRET_HEADER.lower(): secret}
    return run(handle_telegram(settings, store, telegram, headers, body, now=clock, resolver=public_resolver))


def test_a_signed_update_is_handled(settings, store, telegram, clock):
    status, body = _call(settings, store, telegram, clock, json.dumps(text(OWNER, "add COS")).encode())

    assert (status, body["ok"]) == (200, True)
    assert store.profile(OWNER).brands == ["COS"]


def test_a_forged_update_changes_nothing(settings, store, telegram, clock):
    status, _ = _call(settings, store, telegram, clock, json.dumps(text(OWNER, "add COS")).encode(), "x" * 40)

    assert status == 403
    assert store.profile(OWNER) is None and telegram.messages == []


def test_bad_json_is_a_400_and_a_crash_is_still_a_200(settings, store, telegram, clock):
    assert _call(settings, store, telegram, clock, b"{oops")[0] == 400
    telegram.fail_for = {OWNER}

    status, body = _call(settings, store, telegram, clock, json.dumps(text(OWNER, "/start")).encode())

    assert (status, body["action"]) == (200, "error"), "Telegram would retry a poison update forever"


@pytest.fixture
def function_app(monkeypatch, tmp_path):
    import function_app as module

    monkeypatch.setenv("DEALBOT_DB", str(tmp_path / "bot.sqlite"))
    monkeypatch.setenv("DEALBOT_ENGINE_TOKEN", "e" * 40)
    monkeypatch.setenv("DEALBOT_WEBHOOK_SECRET", SECRET)
    monkeypatch.delenv("DEALBOT_TABLE_URL", raising=False)
    monkeypatch.delenv("DEALBOT_TABLE_CONNECTION", raising=False)
    monkeypatch.delenv("WEBSITE_INSTANCE_ID", raising=False)
    module._stores.clear()
    yield module
    module._stores.clear()


def _request(method, url, headers=None, params=None, body=b""):
    return func.HttpRequest(method=method, url=url, headers=headers or {}, params=params or {}, body=body)


def test_the_function_app_routes_the_engine_api(function_app):
    feedback = function_app.engine_feedback.build().get_user_function()

    refused = run(feedback(_request("GET", "/api/engine/feedback")))
    allowed = run(feedback(_request("GET", "/api/engine/feedback", headers={"Authorization": "Bearer " + "e" * 40})))

    assert refused.status_code == 401
    assert allowed.status_code == 200 and json.loads(allowed.get_body())["events"] == []


def test_the_function_app_refuses_unsigned_webhooks(function_app):
    webhook = function_app.telegram_webhook.build().get_user_function()

    response = run(webhook(_request("POST", "/api/telegram", body=json.dumps(text(OWNER, "hi")).encode())))

    assert response.status_code == 403


def test_the_function_app_refuses_non_durable_storage_on_azure(function_app, monkeypatch):
    monkeypatch.setenv("WEBSITE_INSTANCE_ID", "azure-instance")
    monkeypatch.delenv("DEALBOT_DB", raising=False)
    cards = function_app.engine_cards.build().get_user_function()

    response = run(cards(_request("POST", "/api/engine/cards", body=b"{}")))

    assert response.status_code == 503


def test_the_worker_indexes_the_three_routes_and_the_daily_wardrobe_timer(function_app):
    """What the Python worker reads at startup: names, routes, methods, auth level, schedule."""
    indexed = {}
    for function in function_app.app.get_functions():
        trigger = json.loads(function.get_function_json())["bindings"][0]
        if trigger["type"] == "timerTrigger":
            indexed[function.get_function_name()] = (trigger["schedule"], trigger["runOnStartup"], trigger["useMonitor"])
        else:
            indexed[function.get_function_name()] = (trigger["route"], trigger["methods"], trigger["authLevel"])

    assert indexed == {
        "telegram_webhook": ("telegram", ["POST"], "ANONYMOUS"),
        "engine_cards": ("engine/cards", ["POST"], "ANONYMOUS"),
        "engine_feedback": ("engine/feedback", ["GET"], "ANONYMOUS"),
        "wardrobe_timer": ("0 15 5 * * *", False, True),
    }
