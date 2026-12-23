"""POST /telegram/webhook — единственная точка входа update от Telegram."""

from __future__ import annotations

import logging
from typing import Annotated

from aiogram.types import Update
from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import ValidationError

from app.channels.telegram.webhook import WebhookProcessor, verify_webhook_secret
from app.config import Settings

logger = logging.getLogger(__name__)

router = APIRouter()

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"


@router.post("/telegram/webhook")
async def telegram_webhook(
    request: Request,
    secret_token: Annotated[str | None, Header(alias=SECRET_HEADER)] = None,
) -> dict[str, bool]:
    """Принять update обычного бота.

    Ошибки до побочного эффекта возвращают 5xx, чтобы Telegram повторил
    доставку; дедупликация подключается на следующем шаге.
    """
    settings: Settings = request.app.state.settings
    if not verify_webhook_secret(secret_token, settings.telegram_webhook_secret):
        raise HTTPException(status_code=403, detail="forbidden")

    try:
        payload = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail="invalid_json") from exc
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="invalid_update")

    try:
        update = Update.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail="invalid_update") from exc

    processor: WebhookProcessor = request.app.state.webhook_processor
    try:
        await processor.process(update)
    except Exception as exc:
        # Не логируем сообщение исключения: в нём могут оказаться данные клиента.
        logger.error("webhook_processing_failed", extra={"error_type": type(exc).__name__})
        raise HTTPException(status_code=503, detail="temporarily_unavailable") from exc

    return {"ok": True}
