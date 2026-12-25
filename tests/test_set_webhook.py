"""Тесты скрипта ``scripts/set_webhook.py`` (без обращений к Telegram API)."""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "set_webhook.py"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("set_webhook_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


set_webhook = _load()


class _FakeClient:
    def __init__(self, calls: list[tuple[str, Any]]) -> None:
        self.calls = calls

    async def __aenter__(self) -> _FakeClient:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def set_webhook(self, **kwargs: Any) -> bool:
        self.calls.append(("set", kwargs))
        return True

    async def get_webhook_info(self) -> dict[str, Any]:
        self.calls.append(("info", None))
        return {"url": "https://example.onrender.com/telegram/webhook"}


def _patch(monkeypatch: Any) -> list[tuple[str, Any]]:
    calls: list[tuple[str, Any]] = []
    settings = SimpleNamespace(
        telegram_bot_token="123456:fake-token",
        telegram_bot_id=123456,
        telegram_webhook_secret="s" * 32,
        app_base_url="https://example.onrender.com/",
    )
    monkeypatch.setattr(set_webhook, "get_settings", lambda: settings)
    monkeypatch.setattr(
        set_webhook, "TelegramAPIClient", lambda token: _FakeClient(calls)
    )
    return calls


def test_info_only_does_not_call_set_webhook(monkeypatch: Any, capsys: Any) -> None:
    calls = _patch(monkeypatch)
    args = argparse.Namespace(info=True, drop_pending=False)
    assert set_webhook.asyncio.run(set_webhook._run(args)) == 0
    assert [name for name, _ in calls] == ["info"]
    assert "example.onrender.com" in capsys.readouterr().out


def test_set_webhook_then_get_info(monkeypatch: Any) -> None:
    calls = _patch(monkeypatch)
    args = argparse.Namespace(info=False, drop_pending=True)
    assert set_webhook.asyncio.run(set_webhook._run(args)) == 0
    assert [name for name, _ in calls] == ["set", "info"]
    payload = calls[0][1]
    assert payload["url"] == "https://example.onrender.com/telegram/webhook"
    assert payload["secret_token"] == "s" * 32
    assert payload["drop_pending_updates"] is True


def test_main_accepts_info_flag(monkeypatch: Any) -> None:
    calls = _patch(monkeypatch)
    monkeypatch.setattr("sys.argv", ["set_webhook.py", "--info"])
    with pytest.raises(SystemExit) as exc:
        set_webhook.main()
    assert exc.value.code == 0
    assert [name for name, _ in calls] == ["info"]
