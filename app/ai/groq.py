"""Groq через OpenAI-совместимый ``/openai/v1/chat/completions``.

Второй резерв цепочки. Ключ и модель задаются переменными ``GROQ_API_KEY`` и
``GROQ_MODEL``; с пустым или placeholder-ключом провайдер не подключается.
"""

from __future__ import annotations

import httpx

from app.ai.openai_compat import OpenAICompatibleProvider

DEFAULT_GROQ_API_BASE = "https://api.groq.com/openai/v1"


class GroqProvider(OpenAICompatibleProvider):
    """Адаптер Groq (JSON-режим Chat Completions)."""

    name = "groq"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str = DEFAULT_GROQ_API_BASE,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
        max_output_tokens: int = 1024,
        retries: int = 1,
        retry_delay: float = 0.25,
    ) -> None:
        cleaned_key = api_key.strip()
        if not cleaned_key:
            raise ValueError("Groq API key не задан")
        self._base_url = base_url.rstrip("/")
        super().__init__(
            model=model,
            headers={"Authorization": f"Bearer {cleaned_key}"},
            http_client=http_client,
            timeout=timeout,
            max_output_tokens=max_output_tokens,
            retries=retries,
            retry_delay=retry_delay,
        )

    def _url(self) -> str:
        return f"{self._base_url}/chat/completions"
