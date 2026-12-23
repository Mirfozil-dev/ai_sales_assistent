from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from app.config import Settings
from app.db.session import Database
from app.main import create_app


def test_healthz_ok_without_touching_database(
    client: TestClient, monkeypatch: object
) -> None:
    def fail_ping(self: Database) -> None:  # pragma: no cover - не должен вызваться
        raise AssertionError("/healthz не должен обращаться к БД")

    monkeypatch.setattr(Database, "ping", fail_ping)  # type: ignore[attr-defined]
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_returns_503_when_database_unavailable(client: TestClient) -> None:
    # В тестовом конфиге БД указывает на закрытый порт localhost.
    response = client.get("/readyz")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_internal_tick_requires_secret(client: TestClient) -> None:
    assert client.post("/internal/tick").status_code == 403
    wrong = client.post("/internal/tick", headers={"X-Internal-Tick-Secret": "wrong"})
    assert wrong.status_code == 403

    response = client.post(
        "/internal/tick",
        headers={"X-Internal-Tick-Secret": "test-tick-secret-0123456789abcdef"},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "actions": []}


def test_openapi_and_docs_disabled(client: TestClient) -> None:
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


def test_production_app_fails_startup_with_placeholders(
    make_settings: Callable[..., Settings],
) -> None:
    settings = make_settings(
        environment="production",
        app_base_url="http://localhost:8000",
        telegram_bot_token="replace-with-telegram-bot-token",
    )
    app = create_app(settings)
    try:
        with TestClient(app):
            pass
    except Exception as exc:  # ConfigurationError пробрасывается из lifespan
        assert exc.__class__.__name__ == "ConfigurationError"
    else:  # pragma: no cover
        raise AssertionError("Приложение не должно было стартовать с заглушками в production")
