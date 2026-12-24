from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.channels.base import OutboundMessage
from app.channels.telegram.client import TelegramAPIClient, TelegramAPIError

TOKEN = "123456789:AAH-secret-token-value"


def _client(handler: Any) -> TelegramAPIClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return TelegramAPIClient(TOKEN, http_client=http)


async def test_send_text_builds_payload() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 42}})

    client = _client(handler)
    sent = await client.send_text(
        OutboundMessage(
            chat_id=777,
            text="<b>Привет</b>",
            reply_markup={"inline_keyboard": [[{"text": "OK", "callback_data": "t:x"}]]},
            dedup_key="test:1",
        )
    )
    assert sent.message_id == 42
    assert seen["url"] == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    payload = seen["payload"]
    assert payload["chat_id"] == 777
    assert payload["text"] == "<b>Привет</b>"
    assert payload["parse_mode"] == "HTML"
    assert payload["link_preview_options"] == {"is_disabled": True}
    assert payload["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "t:x"
    await client.close()


async def test_delete_message_builds_payload() -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["payload"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True, "result": True})

    client = _client(handler)
    await client.delete_message(777, 42)
    assert seen["url"] == f"https://api.telegram.org/bot{TOKEN}/deleteMessage"
    assert seen["payload"] == {"chat_id": 777, "message_id": 42}
    await client.close()


async def test_retry_after_429_once() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "error_code": 429,
                    "description": "Too Many Requests",
                    "parameters": {"retry_after": 0},
                },
            )
        return httpx.Response(200, json={"ok": True, "result": {"message_id": 43}})

    client = _client(handler)
    sent = await client.send_text(OutboundMessage(chat_id=1, text="x"))
    assert sent.message_id == 43
    assert calls == 2
    await client.close()


async def test_long_retry_after_raises_without_sleeping() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            429,
            json={
                "ok": False,
                "error_code": 429,
                "description": "Too Many Requests",
                "parameters": {"retry_after": 30},
            },
        )

    client = _client(handler)
    with pytest.raises(TelegramAPIError) as exc_info:
        await client.send_text(OutboundMessage(chat_id=1, text="x"))
    assert exc_info.value.error_code == 429
    assert exc_info.value.retry_after == 30.0
    await client.close()


async def test_api_error_does_not_expose_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"ok": False, "error_code": 400, "description": "Bad Request: chat not found"},
        )

    client = _client(handler)
    with pytest.raises(TelegramAPIError) as exc_info:
        await client.send_text(OutboundMessage(chat_id=1, text="x"))
    error = exc_info.value
    assert error.method == "sendMessage"
    assert error.error_code == 400
    assert error.description == "Bad Request: chat not found"
    assert TOKEN not in str(error)
    await client.close()


async def test_answer_callback_and_set_webhook() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        method = str(request.url).rsplit("/", 1)[-1]
        seen.append((method, json.loads(request.content)))
        result: Any = True if method in ("setWebhook", "answerCallbackQuery") else {}
        return httpx.Response(200, json={"ok": True, "result": result})

    client = _client(handler)
    await client.answer_callback("cb-1", text="Кнопка устарела", show_alert=True)
    assert await client.set_webhook(
        url="https://samsa.example.onrender.com/telegram/webhook",
        secret_token="s" * 32,
        allowed_updates=("message", "callback_query"),
    )
    assert seen[0] == (
        "answerCallbackQuery",
        {"callback_query_id": "cb-1", "text": "Кнопка устарела", "show_alert": True},
    )
    assert seen[1][0] == "setWebhook"
    assert seen[1][1]["allowed_updates"] == ["message", "callback_query"]
    assert seen[1][1]["url"].endswith("/telegram/webhook")
    await client.close()


async def test_get_updates_and_delete_webhook_payloads() -> None:
    seen: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        method = str(request.url).rsplit("/", 1)[-1]
        seen.append((method, json.loads(request.content)))
        if method == "getMe":
            return httpx.Response(200, json={"ok": True, "result": {"id": 1, "username": "b"}})
        if method == "getUpdates":
            return httpx.Response(
                200,
                json={"ok": True, "result": [{"update_id": 10}, "skip", {"update_id": 11}]},
            )
        return httpx.Response(200, json={"ok": True, "result": True})

    client = _client(handler)
    assert await client.delete_webhook()
    assert (await client.get_me())["username"] == "b"
    updates = await client.get_updates(
        offset=10, timeout=25, allowed_updates=("message", "callback_query")
    )
    assert updates == [{"update_id": 10}, {"update_id": 11}]
    assert seen[0] == ("deleteWebhook", {})
    assert seen[1] == ("getMe", {})
    assert seen[2] == (
        "getUpdates",
        {"timeout": 25, "offset": 10, "allowed_updates": ["message", "callback_query"]},
    )
    await client.close()
