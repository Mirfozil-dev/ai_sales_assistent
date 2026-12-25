"""FastAPI-приложение: lifespan, подключение роутеров."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.ai.factory import build_ai_chain
from app.ai.guard import AiUsageGuard
from app.ai.policy import AiHandlerConfig
from app.channels.telegram.client import TelegramAPIClient
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import WebhookProcessor
from app.config import Settings, get_settings
from app.db.session import Database
from app.i18n.translator import get_translator
from app.logging_setup import configure_logging
from app.services.ai import AiService
from app.services.ai_alerts import make_admin_notifier
from app.services.health_admin import HealthConfig
from app.services.maintenance import MaintenanceService
from app.web import internal, telegram

logger = logging.getLogger(__name__)


def create_app(
    settings: Settings | None = None,
    *,
    webhook_processor: WebhookProcessor | None = None,
) -> FastAPI:
    """Собрать приложение. Зависимости можно подменить в тестах."""
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        configure_logging(resolved_settings)
        # В production/staging незаменённые заглушки — ошибка запуска.
        resolved_settings.validate_for_runtime()
        # Ошибка в словарях локалей — ошибка запуска, а не тихий пропуск.
        app.state.translator = get_translator()

        placeholders = resolved_settings.placeholder_fields()
        if placeholders:
            logger.warning(
                "configuration_placeholders_in_use",
                extra={"fields": list(placeholders)},
            )

        database = Database.from_settings(resolved_settings)
        app.state.settings = resolved_settings
        app.state.database = database
        # Клиент не делает сетевых вызовов при создании; соединение с БД
        # и Telegram открывается только при первом webhook.
        telegram_client: TelegramAPIClient | None = None
        if webhook_processor is None:
            telegram_client = TelegramAPIClient(resolved_settings.telegram_bot_token)
        notifier = (
            make_admin_notifier(
                database.session_factory,
                telegram_client,
                translator=app.state.translator,
                bootstrap_owner_telegram_id=resolved_settings.bootstrap_owner_telegram_id,
            )
            if telegram_client is not None
            else None
        )
        # AI-цепочка и предохранитель: без ключей цепочка уходит в DisabledProvider,
        # свободный текст получает детерминированный ответ «AI временно недоступен».
        ai_guard = AiUsageGuard(
            database.session_factory, resolved_settings, notifier=notifier
        )
        ai_chain = build_ai_chain(resolved_settings, guard=ai_guard)
        app.state.ai_chain = ai_chain
        app.state.ai_service = None
        if webhook_processor is not None:
            processor = webhook_processor
        else:
            ai_service = AiService(database.session_factory, ai_chain)
            app.state.ai_service = ai_service
            ai_config = AiHandlerConfig.from_settings(
                resolved_settings, ai_chain.active_provider_names
            )
            processor = WebhookProcessor(
                bot_id=resolved_settings.telegram_bot_id or 0,
                session_factory=database.session_factory,
                messaging=telegram_client,
                handler=BotHandler(
                    app.state.translator,
                    ai_config=ai_config,
                    health_config=HealthConfig.from_settings(resolved_settings),
                ),
                lease_seconds=resolved_settings.conversation_lease_seconds,
                bootstrap_owner_telegram_id=resolved_settings.bootstrap_owner_telegram_id,
                ai_service=ai_service,
            )
        app.state.webhook_processor = processor
        # /internal/tick работает только в реальном приложении с Telegram-клиентом:
        # без него (например, в юнит-тестах канала) эндпоинт остаётся no-op.
        app.state.maintenance_service = (
            MaintenanceService(
                database.session_factory,
                messaging=telegram_client,
                retention_days=resolved_settings.message_retention_days,
                translator=app.state.translator,
                bootstrap_owner_telegram_id=resolved_settings.bootstrap_owner_telegram_id,
                default_timezone=resolved_settings.timezone,
            )
            if telegram_client is not None
            else None
        )
        logger.info("app_started")
        try:
            yield
        finally:
            await app.state.ai_chain.aclose()
            if telegram_client is not None:
                await telegram_client.close()
            await database.dispose()
            logger.info("app_stopped")

    app = FastAPI(
        title="Samsa AI Sales Assistant",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    app.include_router(internal.router)
    app.include_router(telegram.router)
    return app


app = create_app()
