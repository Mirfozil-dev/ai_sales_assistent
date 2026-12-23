"""Установить/проверить webhook обычного Telegram-бота.

Запуск:
    python scripts/set_webhook.py            # setWebhook + getWebhookInfo
    python scripts/set_webhook.py --info     # только getWebhookInfo
    python scripts/set_webhook.py --drop-pending
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from app.channels.telegram.client import TelegramAPIClient, TelegramAPIError
from app.channels.telegram.webhook import ALLOWED_UPDATES
from app.config import get_settings, is_placeholder


async def _run(args: argparse.Namespace) -> int:
    settings = get_settings()

    if is_placeholder(settings.telegram_bot_token) or settings.telegram_bot_id is None:
        print("TELEGRAM_BOT_TOKEN не задан или имеет неверный формат.", file=sys.stderr)
        return 1

    async with TelegramAPIClient(settings.telegram_bot_token) as client:
        try:
            if not args.info_only:
                if is_placeholder(settings.telegram_webhook_secret):
                    print("TELEGRAM_WEBHOOK_SECRET не задан (заглушка).", file=sys.stderr)
                    return 1
                url = f"{settings.app_base_url.rstrip('/')}/telegram/webhook"
                await client.set_webhook(
                    url=url,
                    secret_token=settings.telegram_webhook_secret,
                    allowed_updates=list(ALLOWED_UPDATES),
                    drop_pending_updates=args.drop_pending,
                )
                print(f"setWebhook: {url} (allowed_updates={list(ALLOWED_UPDATES)})")
            info = await client.get_webhook_info()
            print(json.dumps(info, ensure_ascii=False, indent=2))
        except TelegramAPIError as exc:
            print(f"Ошибка Telegram API: {exc}", file=sys.stderr)
            return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Установить webhook Telegram-бота")
    parser.add_argument("--info", action="store_true", help="только getWebhookInfo")
    parser.add_argument(
        "--drop-pending",
        action="store_true",
        help="удалить накопившиеся update при установке webhook",
    )
    raise SystemExit(asyncio.run(_run(parser.parse_args())))


if __name__ == "__main__":
    main()
