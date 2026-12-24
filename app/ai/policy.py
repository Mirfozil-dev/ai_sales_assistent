"""Политика AI для обработчиков: интенты, версии согласия и конфиг из settings."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.config import Settings

# Разрешённые интенты для извлечения из свободного текста.
# greeting/thanks/goodbye/operator обслуживаются локализованными шаблонами
# backend (AI не пишет ответы сам); other/низкая уверенность → честное
# «не знаю» + предложение связаться с оператором.
AI_ALLOWED_INTENTS: tuple[str, ...] = (
    "greeting",
    "thanks",
    "goodbye",
    "operator",
    "catalog",
    "cart_add",
    "faq",
    "order",
    "other",
)

PROVIDER_LABEL_KEYS: dict[str, str] = {
    "gemini": "ai.provider.gemini",
    "cloudflare": "ai.provider.cloudflare",
    "openrouter": "ai.provider.openrouter",
    "groq": "ai.provider.groq",
}


@dataclass(frozen=True, slots=True)
class AiHandlerConfig:
    """Настройки AI, нужные обработчикам (без ключей и секретов)."""

    enabled: bool
    providers: tuple[str, ...]
    provider_chain_version: str
    policy_version: str
    retention_days: int = 30

    @property
    def available(self) -> bool:
        return self.enabled and bool(self.providers)

    @property
    def version_token(self) -> str:
        return f"{self.policy_version}:{self.provider_chain_version}"

    @classmethod
    def from_settings(
        cls, settings: Settings, active_providers: tuple[str, ...]
    ) -> AiHandlerConfig:
        return cls(
            enabled=settings.ai_enabled,
            providers=tuple(active_providers),
            provider_chain_version=settings.ai_provider_chain_version,
            policy_version=settings.ai_policy_version,
            retention_days=settings.message_retention_days,
        )
