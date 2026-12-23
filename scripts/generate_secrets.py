"""Сгенерировать значения для TELEGRAM_WEBHOOK_SECRET и INTERNAL_TICK_SECRET.

Запуск: python scripts/generate_secrets.py
Значения нигде не сохраняются автоматически — скопируйте их в .env или Render.
"""

from __future__ import annotations

import secrets

if __name__ == "__main__":
    print(f"TELEGRAM_WEBHOOK_SECRET={secrets.token_hex(32)}")
    print(f"INTERNAL_TICK_SECRET={secrets.token_hex(32)}")
