"""HTTP-клиент Telegram Bot API (обычный бот, без Business)."""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.channels.base import OutboundMessage, SentMessage

TELEGRAM_API_ROOT = "https://api.telegram.org"
MAX_RETRY_AFTER_SECONDS = 5.0


class TelegramAPIError(RuntimeError):
    """Ошибка вызова Bot API. Токен бота в сообщение не попадает."""

    def __init__(
        self,
        method: str,
        error_code: int,
        description: str = "",
        retry_after: float | None = None,
    ) -> None:
        super().__init__(f"Telegram API {method} failed: code={error_code}")
        self.method = method
        self.error_code = error_code
        self.description = description
        self.retry_after = retry_after


class TelegramAPIClient:
    """Минимальный асинхронный клиент Bot API через httpx.

    Реализует только то, что нужно боту: отправка/редактирование сообщений,
    ответ на callback, chat action и служебные методы webhook.
    """

    def __init__(
        self,
        token: str,
        *,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
    ) -> None:
        self._token = token
        self._owns_http = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout)

    async def close(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def __aenter__(self) -> TelegramAPIClient:
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def _call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        url = f"{TELEGRAM_API_ROOT}/bot{self._token}/{method}"
        response = await self._http.post(url, json=payload or {})
        try:
            data = response.json()
        except ValueError:
            data = {}

        parameters = data.get("parameters") if isinstance(data, dict) else None
        retry_after = parameters.get("retry_after") if isinstance(parameters, dict) else None
        if response.status_code == 429 and isinstance(retry_after, (int, float)):
            if retry_after <= MAX_RETRY_AFTER_SECONDS:
                await asyncio.sleep(float(retry_after))
                response = await self._http.post(url, json=payload or {})
                try:
                    data = response.json()
                except ValueError:
                    data = {}
            else:
                raise TelegramAPIError(method, 429, "Too Many Requests", float(retry_after))

        if not isinstance(data, dict):
            data = {}
        if not data.get("ok"):
            error_code = (
                int(data.get("error_code", response.status_code))
                if isinstance(data, dict)
                else response.status_code
            )
            description = str(data.get("description", "")) if isinstance(data, dict) else ""
            raise TelegramAPIError(method, error_code, description)
        return data.get("result")

    # ---------- MessagingPort ----------

    async def send_text(self, message: OutboundMessage) -> SentMessage:
        payload: dict[str, Any] = {
            "chat_id": message.chat_id,
            "text": message.text,
            "parse_mode": message.parse_mode,
            "link_preview_options": {"is_disabled": True},
        }
        if message.reply_markup is not None:
            payload["reply_markup"] = message.reply_markup
        result = await self._call("sendMessage", payload)
        return SentMessage(message_id=int(result["message_id"]))

    async def edit_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        *,
        reply_markup: dict[str, Any] | None = None,
        parse_mode: str = "HTML",
    ) -> None:
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": parse_mode,
            "link_preview_options": {"is_disabled": True},
        }
        if reply_markup is not None:
            payload["reply_markup"] = reply_markup
        await self._call("editMessageText", payload)

    async def delete_message(self, chat_id: int, message_id: int) -> None:
        await self._call(
            "deleteMessage",
            {"chat_id": chat_id, "message_id": message_id},
        )

    async def remove_reply_keyboard(self, chat_id: int) -> None:
        await self._call(
            "sendMessage",
            {
                "chat_id": chat_id,
                "text": "\u2063",  # невидимый разделитель, чтобы убрать reply-клавиатуру
                "reply_markup": {"remove_keyboard": True},
            },
        )

    async def answer_callback(
        self,
        callback_id: str,
        *,
        text: str | None = None,
        show_alert: bool = False,
    ) -> None:
        payload: dict[str, Any] = {"callback_query_id": callback_id}
        if text is not None:
            payload["text"] = text
            payload["show_alert"] = show_alert
        await self._call("answerCallbackQuery", payload)

    async def send_chat_action(self, chat_id: int, action: str = "typing") -> None:
        await self._call("sendChatAction", {"chat_id": chat_id, "action": action})

    # ---------- Служебные методы ----------

    async def set_webhook(
        self,
        *,
        url: str,
        secret_token: str,
        allowed_updates: tuple[str, ...] | list[str],
        drop_pending_updates: bool = False,
    ) -> bool:
        result = await self._call(
            "setWebhook",
            {
                "url": url,
                "secret_token": secret_token,
                "allowed_updates": list(allowed_updates),
                "drop_pending_updates": drop_pending_updates,
            },
        )
        return bool(result)

    async def get_webhook_info(self) -> dict[str, Any]:
        result = await self._call("getWebhookInfo")
        return dict(result) if isinstance(result, dict) else {}

    async def delete_webhook(self) -> bool:
        return bool(await self._call("deleteWebhook"))

    async def get_me(self) -> dict[str, Any]:
        result = await self._call("getMe")
        return dict(result) if isinstance(result, dict) else {}

    async def get_updates(
        self,
        *,
        offset: int | None = None,
        timeout: int = 25,
        allowed_updates: tuple[str, ...] | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Получить обновления через long polling (локальный запуск без webhook)."""
        payload: dict[str, Any] = {"timeout": timeout}
        if offset is not None:
            payload["offset"] = offset
        if allowed_updates is not None:
            payload["allowed_updates"] = list(allowed_updates)
        result = await self._call("getUpdates", payload)
        if not isinstance(result, list):
            return []
        return [item for item in result if isinstance(item, dict)]
