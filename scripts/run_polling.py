"""Локальный запуск бота через long polling — без публичного webhook и туннеля.

Запуск (при поднятом PostgreSQL и применённых миграциях):
    python scripts/run_polling.py

Скрипт использует те же обработчики, БД, outbox и локали, что и webhook-режим,
но сам забирает обновления через ``getUpdates``. На старте снимает webhook,
если он был установлен (например, после деплоя на Render), иначе Telegram
не отдаст обновления через ``getUpdates``. Для production не предназначен:
там основной режим — webhook.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from contextlib import suppress

from aiogram.types import Update

from app.ai.factory import build_ai_chain
from app.ai.guard import AiUsageGuard
from app.ai.policy import AiHandlerConfig
from app.channels.telegram.client import TelegramAPIClient, TelegramAPIError
from app.channels.telegram.handlers import BotHandler
from app.channels.telegram.webhook import ALLOWED_UPDATES, WebhookProcessor
from app.config import Settings, get_settings, is_placeholder
from app.db.session import Database
from app.i18n.translator import get_translator
from app.logging_setup import configure_logging
from app.services.ai import AiService
from app.services.ai_alerts import make_admin_notifier
from app.services.health_admin import HealthConfig

logger = logging.getLogger("app.polling")


async def _poll(
    client: TelegramAPIClient,
    processor: WebhookProcessor,
    stop: asyncio.Event,
) -> None:
    offset: int | None = None
    while not stop.is_set():
        try:
            raw_updates = await client.get_updates(
                offset=offset,
                timeout=25,
                allowed_updates=ALLOWED_UPDATES,
            )
        except TelegramAPIError as exc:
            logger.error(
                "polling_telegram_error",
                extra={"method": exc.method, "status_code": exc.error_code},
            )
            if exc.error_code == 409:
                # Webhook мог быть установлен заново (например, деплоем Render).
                with suppress(TelegramAPIError):
                    await client.delete_webhook()
            await asyncio.sleep(3)
            continue
        except Exception as exc:
            logger.error("polling_network_error", extra={"error_type": type(exc).__name__})
            await asyncio.sleep(3)
            continue

        for raw in raw_updates:
            try:
                update = Update.model_validate(raw)
            except Exception as exc:
                logger.warning("polling_invalid_update", extra={"error_type": type(exc).__name__})
            else:
                update_id = update.update_id
                offset = max(offset or 0, update_id + 1)
                try:
                    await processor.process(update)
                except Exception as exc:
                    # Локальный режим: не застреваем на одном update, пишем только тип ошибки.
                    logger.error(
                        "update_processing_failed",
                        extra={"error_type": type(exc).__name__},
                    )
            if stop.is_set():
                return


async def _run(settings: Settings) -> int:
    if is_placeholder(settings.telegram_bot_token) or settings.telegram_bot_id is None:
        print("TELEGRAM_BOT_TOKEN не задан или имеет неверный формат.", file=sys.stderr)
        return 1

    database = Database.from_settings(settings)
    try:
        await database.ping()
    except Exception as exc:
        await database.dispose()
        print(f"PostgreSQL недоступен: {type(exc).__name__}. Запустите: docker compose up -d db")
        return 1

    translator = get_translator()
    client = TelegramAPIClient(settings.telegram_bot_token, timeout=40.0)
    ai_guard = AiUsageGuard(
        database.session_factory,
        settings,
        notifier=make_admin_notifier(
            database.session_factory,
            client,
            translator=translator,
            bootstrap_owner_telegram_id=settings.bootstrap_owner_telegram_id,
        ),
    )
    ai_chain = build_ai_chain(settings, guard=ai_guard)
    ai_service = AiService(database.session_factory, ai_chain)
    ai_config = AiHandlerConfig.from_settings(settings, ai_chain.active_provider_names)
    processor = WebhookProcessor(
        bot_id=settings.telegram_bot_id,
        session_factory=database.session_factory,
        messaging=client,
        handler=BotHandler(
            translator,
            ai_config=ai_config,
            health_config=HealthConfig.from_settings(settings),
        ),
        lease_seconds=settings.conversation_lease_seconds,
        bootstrap_owner_telegram_id=settings.bootstrap_owner_telegram_id,
        ai_service=ai_service,
    )
    print(
        "AI: "
        + (", ".join(ai_chain.active_provider_names) or "нет активных провайдеров"),
        flush=True,
    )

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(sig, stop.set)

    try:
        info = await client.get_webhook_info()
        if info.get("url"):
            await client.delete_webhook()
            logger.info("webhook_removed_for_polling")
        me = await client.get_me()
        print(
            f"Бот @{me.get('username', '?')} запущен в режиме polling. Ctrl+C — остановить.",
            flush=True,
        )
        poll_task = asyncio.create_task(_poll(client, processor, stop))

        async def _paused() -> None:
            await stop.wait()
            poll_task.cancel()

        pause_task = asyncio.create_task(_paused())
        with suppress(asyncio.CancelledError):
            await poll_task
        pause_task.cancel()
        with suppress(asyncio.CancelledError):
            await pause_task
    except TelegramAPIError as exc:
        print(
            f"Ошибка Telegram API ({exc.method}, код {exc.error_code}): "
            "проверьте TELEGRAM_BOT_TOKEN.",
            file=sys.stderr,
        )
        return 1
    except Exception as exc:
        print(f"Не удалось запустить polling: {type(exc).__name__}", file=sys.stderr)
        return 1
    finally:
        await ai_chain.aclose()
        await client.close()
        await database.dispose()
    return 0


def main() -> None:
    settings = get_settings()
    configure_logging(settings)
    try:
        raise SystemExit(asyncio.run(_run(settings)))
    except KeyboardInterrupt:
        raise SystemExit(130) from None


if __name__ == "__main__":
    main()
