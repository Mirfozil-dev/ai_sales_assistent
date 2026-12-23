from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi.testclient import TestClient

from app.channels.base import EventType
from app.channels.telegram.webhook import WebhookProcessor
from app.config import Settings
from app.main import create_app

SECRET = "test-webhook-secret-0123456789abcdef"
HEADERS = {"X-Telegram-Bot-Api-Secret-Token": SECRET}


def message_update(
    update_id: int = 1,
    *,
    text: str | None = "Salom",
    location: dict[str, Any] | None = None,
    chat_id: int = 777,
    user_id: int = 777,
    message_id: int = 10,
    chat_type: str = "private",
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": message_id,
        "date": 1766500000,
        "chat": {"id": chat_id, "type": chat_type},
        "from": {"id": user_id, "is_bot": False, "first_name": "Test"},
    }
    if text is not None:
        message["text"] = text
    if location is not None:
        message["location"] = location
    return {"update_id": update_id, "message": message}


def callback_update(
    update_id: int = 2, *, data: str = "t:abc123", chat_id: int = 777
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": "cb-1",
            "from": {"id": chat_id, "is_bot": False, "first_name": "Test"},
            "chat_instance": "ci-1",
            "data": data,
            "message": {
                "message_id": 10,
                "date": 1766500000,
                "chat": {"id": chat_id, "type": "private"},
                "from": {"id": 123456789, "is_bot": True, "first_name": "Bot"},
                "text": "menu",
            },
        },
    }


def test_webhook_rejects_missing_or_wrong_secret(client: TestClient, events: list[Any]) -> None:
    payload = message_update()
    assert client.post("/telegram/webhook", json=payload).status_code == 403
    response = client.post(
        "/telegram/webhook",
        json=payload,
        headers={"X-Telegram-Bot-Api-Secret-Token": "wrong-secret"},
    )
    assert response.status_code == 403
    assert events == []


def test_webhook_get_not_allowed(client: TestClient) -> None:
    assert client.get("/telegram/webhook").status_code == 405


def test_webhook_accepts_text_message(client: TestClient, events: list[Any]) -> None:
    response = client.post("/telegram/webhook", json=message_update(), headers=HEADERS)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert len(events) == 1
    event = events[0]
    assert event.event_type is EventType.MESSAGE
    assert event.bot_id == 123456789
    assert event.external_chat_id == 777
    assert event.external_user_id == 777
    assert event.external_message_id == 10
    assert event.text == "Salom"
    assert event.location is None
    assert event.is_private_chat is True


def test_webhook_accepts_location_message(client: TestClient, events: list[Any]) -> None:
    payload = message_update(
        update_id=5,
        text=None,
        location={"latitude": 30.04442, "longitude": 31.235712, "horizontal_accuracy": 12.5},
    )
    response = client.post("/telegram/webhook", json=payload, headers=HEADERS)
    assert response.status_code == 200
    assert len(events) == 1
    event = events[0]
    assert event.event_type is EventType.MESSAGE
    assert event.text is None
    assert event.location is not None
    assert event.location.latitude == 30.04442
    assert event.location.longitude == 31.235712
    assert event.location.horizontal_accuracy == 12.5


def test_webhook_accepts_callback_token(client: TestClient, events: list[Any]) -> None:
    response = client.post("/telegram/webhook", json=callback_update(), headers=HEADERS)
    assert response.status_code == 200
    event = events[0]
    assert event.event_type is EventType.CALLBACK
    assert event.callback_id == "cb-1"
    assert event.callback_token == "abc123"
    assert event.external_chat_id == 777
    assert event.external_message_id == 10


def test_webhook_ignores_group_chat(client: TestClient, events: list[Any]) -> None:
    payload = message_update(chat_id=-100123456, chat_type="group", text="Salom")
    response = client.post("/telegram/webhook", json=payload, headers=HEADERS)
    assert response.status_code == 200
    assert events == []


def test_webhook_ignores_unhandled_update_types(client: TestClient, events: list[Any]) -> None:
    response = client.post("/telegram/webhook", json={"update_id": 77}, headers=HEADERS)
    assert response.status_code == 200
    assert events == []


def test_webhook_rejects_broken_json(client: TestClient) -> None:
    response = client.post(
        "/telegram/webhook",
        content=b"{not-json",
        headers={**HEADERS, "Content-Type": "application/json"},
    )
    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_json"


def test_webhook_rejects_invalid_update(client: TestClient) -> None:
    response = client.post("/telegram/webhook", json={"foo": "bar"}, headers=HEADERS)
    assert response.status_code == 400
    assert response.json()["detail"] == "invalid_update"


def test_webhook_returns_503_on_processor_error(make_settings: Callable[..., Settings]) -> None:
    settings = make_settings()

    async def boom(_: Any) -> None:
        raise RuntimeError("temporary failure with internal details")

    app = create_app(
        settings,
        webhook_processor=WebhookProcessor(bot_id=123456789, on_event=boom),
    )
    with TestClient(app) as test_client:
        response = test_client.post("/telegram/webhook", json=message_update(), headers=HEADERS)
    assert response.status_code == 503
    assert response.json()["detail"] == "temporarily_unavailable"
    assert "internal details" not in response.text
