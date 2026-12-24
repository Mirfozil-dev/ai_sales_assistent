"""Сборка AI-цепочки из настроек приложения.

Провайдеры подключаются только если включён ``AI_ENABLED``, имя есть в
``AI_PROVIDER_CHAIN`` и заданы его ключи (не заглушки). Порядок цепочки
сохраняется; при пустом списке работает ``DisabledProvider``. Внутри Gemini
и OpenRouter дополнительно пробуются резервные модели из
``GEMINI_FALLBACK_MODELS`` / ``OPENROUTER_FALLBACK_MODELS``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import httpx

from app.ai.chain import AIChain
from app.ai.cloudflare import CloudflareProvider
from app.ai.gemini import GeminiProvider
from app.ai.groq import GroqProvider
from app.ai.openrouter import OpenRouterProvider
from app.config import Settings, is_placeholder

if TYPE_CHECKING:
    from app.ai.base import AIProvider, AttemptGuard


def build_ai_chain(
    settings: Settings,
    *,
    http_client: httpx.AsyncClient | None = None,
    guard: AttemptGuard | None = None,
) -> AIChain:
    providers: list[AIProvider] = []
    if settings.ai_enabled:
        for provider_name in settings.ai_providers:
            if (
                provider_name == "gemini"
                and not is_placeholder(settings.gemini_api_key)
                and not is_placeholder(settings.gemini_model)
            ):
                providers.append(
                    GeminiProvider(
                        api_key=settings.gemini_api_key,
                        model=settings.gemini_model,
                        fallback_models=settings.gemini_fallback_model_list,
                        http_client=http_client,
                    )
                )
            elif (
                provider_name == "cloudflare"
                and not is_placeholder(settings.cloudflare_account_id)
                and not is_placeholder(settings.cloudflare_api_token)
                and not is_placeholder(settings.cloudflare_model)
            ):
                providers.append(
                    CloudflareProvider(
                        account_id=settings.cloudflare_account_id,
                        api_token=settings.cloudflare_api_token,
                        model=settings.cloudflare_model,
                        http_client=http_client,
                    )
                )
            elif (
                provider_name == "openrouter"
                and not is_placeholder(settings.openrouter_api_key)
                and not is_placeholder(settings.openrouter_model)
            ):
                providers.append(
                    OpenRouterProvider(
                        api_key=settings.openrouter_api_key,
                        model=settings.openrouter_model,
                        fallback_models=settings.openrouter_fallback_model_list,
                        http_client=http_client,
                    )
                )
            elif provider_name == "groq" and not is_placeholder(settings.groq_api_key):
                providers.append(
                    GroqProvider(
                        api_key=settings.groq_api_key,
                        model=settings.groq_model,
                        http_client=http_client,
                    )
                )
    return AIChain(
        providers,
        total_timeout_ms=settings.ai_total_timeout_ms,
        guard=guard,
    )
