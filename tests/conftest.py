from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.channels.telegram.webhook import WebhookProcessor
from app.config import Settings
from app.main import create_app

TEST_TOKEN = "123456789:TEST-token_abc"
TEST_WEBHOOK_SECRET = "test-webhook-secret-0123456789abcdef"
TEST_TICK_SECRET = "test-tick-secret-0123456789abcdef"


@pytest.fixture
def make_settings() -> Callable[..., Settings]:
    def _make(**overrides: Any) -> Settings:
        values: dict[str, Any] = {
            "environment": "test",
            "app_base_url": "https://example.test",
            "telegram_bot_token": TEST_TOKEN,
            "telegram_webhook_secret": TEST_WEBHOOK_SECRET,
            "internal_tick_secret": TEST_TICK_SECRET,
            "bootstrap_owner_telegram_id": 123456789,
            "database_url": "postgresql+asyncpg://samsa:samsa@127.0.0.1:1/samsa",
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)

    return _make


@pytest.fixture
def events() -> list[Any]:
    return []


@pytest.fixture
def client(make_settings: Callable[..., Settings], events: list[Any]) -> Iterator[TestClient]:
    settings = make_settings()

    async def on_event(event: Any) -> None:
        events.append(event)

    app = create_app(
        settings,
        webhook_processor=WebhookProcessor(
            bot_id=settings.telegram_bot_id or 0,
            on_event=on_event,
        ),
    )
    with TestClient(app) as test_client:
        yield test_client
