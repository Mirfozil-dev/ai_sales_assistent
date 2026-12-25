"""Служебные эндпоинты: /healthz, /readyz, /internal/tick."""

from __future__ import annotations

import asyncio
import hmac
import logging
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from app.db.session import Database

logger = logging.getLogger(__name__)

router = APIRouter()

READYZ_TIMEOUT_SECONDS = 3.0


def _secret_matches(provided: str | None, expected: str) -> bool:
    """Сравнение секрета за постоянное время."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Процесс жив. БД не трогаем, чтобы не будить Neon и не тратить CU-hours."""
    return {"status": "ok"}


@router.get("/readyz")
async def readyz(request: Request) -> JSONResponse:
    """Короткая проверка доступности БД. Наружу — без подробностей."""
    database: Database = request.app.state.database
    try:
        await asyncio.wait_for(database.ping(), timeout=READYZ_TIMEOUT_SECONDS)
    except Exception as exc:
        logger.warning("readyz_unavailable", extra={"error_type": type(exc).__name__})
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return JSONResponse(status_code=200, content={"status": "ok"})


@router.post("/internal/tick")
async def internal_tick(
    request: Request,
    x_internal_tick_secret: Annotated[str | None, Header(alias="X-Internal-Tick-Secret")] = None,
) -> dict[str, Any]:
    """Идемпотентная уборка: истечение броней, добор outbox и ретенция.

    Вызывается редко (вручную или внешним планировщиком); корректность
    заказов и доставка сообщений не зависят от его вызова.
    """
    settings = request.app.state.settings
    if not _secret_matches(x_internal_tick_secret, settings.internal_tick_secret):
        raise HTTPException(status_code=403, detail="forbidden")
    service = getattr(request.app.state, "maintenance_service", None)
    if service is None:
        return {"ok": True, "actions": []}
    try:
        report = await service.run_tick()
    except Exception as exc:
        # Как и в webhook, не раскрываем наружу детали БД/исключения.
        logger.error("internal_tick_failed", extra={"error_type": type(exc).__name__})
        raise HTTPException(status_code=503, detail="temporarily_unavailable") from exc
    return {"ok": True, "actions": report.actions()}
