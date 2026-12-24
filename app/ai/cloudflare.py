"""Cloudflare Workers AI через OpenAI-совместимый ``/ai/v1/chat/completions``.

Первый резерв цепочки после Gemini. Аккаунт, API-токен и модель задаются
переменными ``CLOUDFLARE_ACCOUNT_ID``, ``CLOUDFLARE_API_TOKEN``,
``CLOUDFLARE_MODEL``; с неполными данными провайдер не подключается.
"""

from __future__ import annotations

import httpx

from app.ai.openai_compat import OpenAICompatibleProvider

DEFAULT_CLOUDFLARE_API_BASE = "https://api.cloudflare.com/client/v4/accounts"


class CloudflareProvider(OpenAICompatibleProvider):
    """Адаптер Workers AI (JSON-режим Chat Completions)."""

    name = "cloudflare"

    def __init__(
        self,
        account_id: str,
        api_token: str,
        model: str,
        *,
        base_url: str = DEFAULT_CLOUDFLARE_API_BASE,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 10.0,
        max_output_tokens: int = 1024,
        retries: int = 1,
        retry_delay: float = 0.25,
    ) -> None:
        cleaned_account = account_id.strip()
        cleaned_token = api_token.strip()
        if not cleaned_account:
            raise ValueError("Cloudflare account_id не задан")
        if not cleaned_token:
            raise ValueError("Cloudflare API token не задан")
        self._account_id = cleaned_account
        self._base_url = base_url.rstrip("/")
        super().__init__(
            model=model,
            headers={"Authorization": f"Bearer {cleaned_token}"},
            http_client=http_client,
            timeout=timeout,
            max_output_tokens=max_output_tokens,
            retries=retries,
            retry_delay=retry_delay,
        )

    def _url(self) -> str:
        return f"{self._base_url}/{self._account_id}/ai/v1/chat/completions"
