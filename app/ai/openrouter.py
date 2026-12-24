"""OpenRouter через OpenAI-совместимый ``/api/v1/chat/completions``.

Резервный провайдер цепочки (временно вместо Groq). Ключ и модели задаются
переменными ``OPENROUTER_API_KEY``, ``OPENROUTER_MODEL`` и
``OPENROUTER_FALLBACK_MODELS`` (через запятую); с пустым или placeholder-ключом
провайдер не подключается.

Для бесплатных reasoning-моделей OpenRouter отключаем reasoning
(``reasoning: {"enabled": false}``), чтобы модель не тратила лимит токенов на
рассуждения и успевала вернуть JSON в бюджет времени. Модели, для которых
reasoning обязателен, не выбираем в ``OPENROUTER_MODEL``/fallback.
"""

from __future__ import annotations

from collections.abc import Sequence

import httpx

from app.ai.openai_compat import OpenAICompatibleProvider

DEFAULT_OPENROUTER_API_BASE = "https://openrouter.ai/api/v1"


class OpenRouterProvider(OpenAICompatibleProvider):
    """Адаптер OpenRouter (JSON-режим Chat Completions)."""

    name = "openrouter"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        fallback_models: Sequence[str] = (),
        base_url: str = DEFAULT_OPENROUTER_API_BASE,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
        max_output_tokens: int = 1024,
        retries: int = 1,
        retry_delay: float = 0.25,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ValueError("OpenRouter API key не задан")
        self._base_url = base_url.rstrip("/")
        super().__init__(
            model=model,
            fallback_models=fallback_models,
            headers={
                "Authorization": f"Bearer {cleaned_key}",
                "X-Title": "Samsa AI Sales Assistant",
            },
            http_client=http_client,
            timeout=timeout,
            max_output_tokens=max_output_tokens,
            retries=retries,
            retry_delay=retry_delay,
            extra_body={"reasoning": {"enabled": False}},
        )

    def _url(self) -> str:
        return f"{self._base_url}/chat/completions"
