"""Быстрая проверка подключения AI-провайдеров без запуска бота.

Запуск:
    python scripts/check_ai.py

Делает один тестовый запрос извлечения намерения и один запрос подбора FAQ,
печатает активных провайдеров и результат. Ключ и текст запроса не логируются.
"""

from __future__ import annotations

import asyncio
import sys

from app.ai.base import CatalogHint, FaqSnippet
from app.ai.factory import build_ai_chain
from app.config import get_settings


async def _run() -> int:
    settings = get_settings()
    chain = build_ai_chain(settings)
    try:
        providers = ",".join(chain.active_provider_names) or "(нет — DisabledProvider)"
        print(
            f"AI_ENABLED={settings.ai_enabled}, "
            f"цепочка={','.join(settings.ai_providers) or '(пусто)'}, "
            f"активные провайдеры={providers}"
        )
        if not chain.active_provider_names:
            print(
                "Нет активных AI-провайдеров: проверьте ключи провайдеров "
                "и AI_PROVIDER_CHAIN в .env.",
                file=sys.stderr,
            )
            return 1
        models = ", ".join(
            f"{provider.name}="
            + " > ".join(
                str(name)
                for name in (
                    getattr(provider, "models", None)
                    or (getattr(provider, "model", "?"),)
                )
            )
            for provider in chain.providers
        )
        print(f"Модели: {models}")

        hints = [
            CatalogHint(product_id="beef", sku="samosa_beef", name="Beef samosa", pack_size=4),
            CatalogHint(
                product_id="chicken", sku="samosa_chicken", name="Chicken samosa", pack_size=4
            ),
            CatalogHint(
                product_id="juice", sku="tomato_juice_1l", name="Tomato juice 1 L", pack_size=1
            ),
        ]
        extraction = await chain.extract(
            "Хочу две упаковки самсы с говядиной на завтра",
            "ru",
            ["cart_add", "catalog", "faq", "other"],
            hints,
        )
        print(f"extract: {extraction.model_dump_json() if extraction else None}")

        snippets = [
            FaqSnippet(
                knowledge_entry_id="faq-pickup",
                question="Где и когда забрать заказ?",
                answer="Самовывоз бесплатный; адрес и часы подтверждает администратор.",
            ),
            FaqSnippet(
                knowledge_entry_id="faq-payment",
                question="Как оплатить заказ?",
                answer="Оплата наличными при получении.",
            ),
        ]
        faq = await chain.match_faq("Можно оплатить картой?", "ru", snippets)
        print(f"match_faq: {faq.model_dump_json() if faq else None}")
        return 0 if extraction is not None else 1
    finally:
        await chain.aclose()


def main() -> None:
    raise SystemExit(asyncio.run(_run()))


if __name__ == "__main__":
    main()
