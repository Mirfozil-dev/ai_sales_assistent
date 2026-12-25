"""Настройки приложения из переменных окружения.

Заглушки вида ``replace-with-...`` и ``BOOTSTRAP_OWNER_TELEGRAM_ID=0``
допустимы локально, но в production/staging приложение не стартует,
пока они не заменены реальными значениями (см. ``validate_for_runtime``).
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PLACEHOLDER_PREFIX = "replace-with-"
ALLOWED_AI_PROVIDERS = frozenset({"gemini", "cloudflare", "openrouter", "groq"})
SECRET_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
TELEGRAM_TOKEN_PATTERN = re.compile(r"^(\d+):[A-Za-z0-9_-]+$")
MIN_PRODUCTION_SECRET_LENGTH = 32
ALLOWED_LOG_LEVELS = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

Environment = Literal["development", "staging", "production", "test"]


class ConfigurationError(RuntimeError):
    """Конфигурация не прошла проверку запуска (без раскрытия значений)."""


def is_placeholder(value: str | None) -> bool:
    """Пустое значение или незаменённая заглушка ``replace-with-...``."""
    return not value or value.strip().lower().startswith(PLACEHOLDER_PREFIX)


def to_asyncpg_url(url: str) -> str:
    """Привести URL PostgreSQL к виду, пригодному для SQLAlchemy + asyncpg.

    - ``postgres://`` и ``postgresql://`` → ``postgresql+asyncpg://``;
    - ``sslmode=require`` → ``ssl=require`` (формат Neon);
    - ``channel_binding=require`` удаляется (его не понимает asyncpg);
    - остальные параметры сохраняются.
    """
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://"):
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    parts = urlsplit(url)
    query: list[tuple[str, str]] = []
    seen_ssl = False
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        if key == "channel_binding":
            continue
        if key == "sslmode":
            key = "ssl"
        if key == "ssl":
            if seen_ssl:
                continue
            seen_ssl = True
        query.append((key, value))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---------- Приложение ----------
    environment: Environment = "development"
    port: int = 8000
    app_base_url: str = "http://localhost:8000"
    timezone: str = "Africa/Cairo"
    currency: str = "EGP"
    log_level: str = "INFO"

    # ---------- Telegram (обычный бот через BotFather) ----------
    telegram_bot_token: str = f"{PLACEHOLDER_PREFIX}telegram-bot-token"
    telegram_webhook_secret: str = f"{PLACEHOLDER_PREFIX}webhook-secret"
    bootstrap_owner_telegram_id: int = 0

    # ---------- PostgreSQL ----------
    database_url: str = "postgresql+asyncpg://samsa:samsa@localhost:5432/samsa"
    database_direct_url: str = ""
    db_pool_size: int = 2
    db_max_overflow: int = 1
    db_connect_timeout_seconds: float = 5.0

    # ---------- Внутренние эндпоинты ----------
    internal_tick_secret: str = f"{PLACEHOLDER_PREFIX}internal-tick-secret"

    # ---------- AI ----------
    ai_enabled: bool = True
    ai_provider_chain: str = "gemini,cloudflare,openrouter"
    ai_provider_chain_version: str = "v2"
    ai_policy_version: str = "v1"
    gemini_api_key: str = f"{PLACEHOLDER_PREFIX}gemini-api-key"
    gemini_model: str = "gemini-3.5-flash-lite"
    # Резервные модели Gemini через запятую: пробуются по порядку, если
    # основная модель вернула ошибку/пустой ответ (но не невалидную схему).
    gemini_fallback_models: str = "gemini-3.1-flash-lite-preview"
    cloudflare_account_id: str = f"{PLACEHOLDER_PREFIX}cloudflare-account-id"
    cloudflare_api_token: str = f"{PLACEHOLDER_PREFIX}cloudflare-api-token"
    cloudflare_model: str = f"{PLACEHOLDER_PREFIX}cloudflare-model"
    openrouter_api_key: str = f"{PLACEHOLDER_PREFIX}openrouter-api-key"
    openrouter_model: str = "nvidia/nemotron-3.5-super-vl:free"
    openrouter_fallback_models: str = (
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free,openrouter/free"
    )
    groq_api_key: str = f"{PLACEHOLDER_PREFIX}groq-api-key"
    groq_model: str = "openai/gpt-oss-20b"
    ai_daily_request_limit: int = 60
    ai_rpm_limit: int = 8
    ai_total_timeout_ms: int = 7000
    # Per-customer антиспам: сколько extract-вызовов в бизнес-день и пауза между ними.
    ai_customer_daily_limit: int = 20
    ai_customer_cooldown_seconds: int = 3
    # Окно дедупликации уведомления администраторам о полном отказе AI.
    ai_alert_window_seconds: int = 900

    # ---------- Хранение и блокировки ----------
    message_retention_days: int = 30
    conversation_lease_seconds: int = 30

    @field_validator("app_base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if not (value.startswith("http://") or value.startswith("https://")):
            raise ValueError("APP_BASE_URL должен начинаться с http:// или https://")
        return value

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ValueError(f"Неизвестный часовой пояс: {value}") from exc
        return value

    @field_validator("currency")
    @classmethod
    def _validate_currency(cls, value: str) -> str:
        value = value.strip().upper()
        if value != "EGP":
            raise ValueError("В MVP валюта зафиксирована: EGP")
        return value

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in ALLOWED_LOG_LEVELS:
            raise ValueError("LOG_LEVEL: допустимы DEBUG, INFO, WARNING, ERROR, CRITICAL")
        return value

    @field_validator("ai_provider_chain")
    @classmethod
    def _validate_ai_chain(cls, value: str) -> str:
        providers = [item.strip().lower() for item in value.split(",") if item.strip()]
        unknown = sorted(set(providers) - ALLOWED_AI_PROVIDERS)
        if unknown:
            raise ValueError(f"AI_PROVIDER_CHAIN: неизвестные провайдеры: {', '.join(unknown)}")
        return ",".join(providers)

    @field_validator("gemini_fallback_models", "openrouter_fallback_models")
    @classmethod
    def _validate_fallback_models(cls, value: str) -> str:
        models: list[str] = []
        for item in value.split(","):
            name = item.strip()
            if name and name not in models:
                models.append(name)
        return ",".join(models)

    @field_validator(
        "ai_daily_request_limit",
        "ai_rpm_limit",
        "ai_total_timeout_ms",
        "ai_customer_daily_limit",
        "ai_alert_window_seconds",
        "message_retention_days",
        "conversation_lease_seconds",
    )
    @classmethod
    def _validate_positive_limit(cls, value: int) -> int:
        if value < 1:
            raise ValueError("Лимиты и сроки хранения должны быть положительными")
        return value

    @field_validator("ai_customer_cooldown_seconds")
    @classmethod
    def _validate_cooldown(cls, value: int) -> int:
        if value < 0:
            raise ValueError("AI_CUSTOMER_COOLDOWN_SECONDS не может быть отрицательным")
        return value

    @field_validator("database_url", "database_direct_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        if not value:
            return value
        if not value.startswith(("postgres://", "postgresql://", "postgresql+asyncpg://")):
            raise ValueError("URL базы данных должен начинаться с postgresql:// или postgres://")
        return value

    @model_validator(mode="after")
    def _fill_direct_url(self) -> Settings:
        if not self.database_direct_url:
            self.database_direct_url = self.database_url
        return self

    # ---------- Свойства ----------

    @property
    def is_strict(self) -> bool:
        """В этих окружениях заглушки и небезопасные значения запрещены."""
        return self.environment in ("production", "staging")

    @property
    def ai_providers(self) -> tuple[str, ...]:
        return tuple(item for item in self.ai_provider_chain.split(",") if item)

    @property
    def telegram_bot_id(self) -> int | None:
        match = TELEGRAM_TOKEN_PATTERN.match(self.telegram_bot_token.strip())
        return int(match.group(1)) if match else None

    @property
    def gemini_fallback_model_list(self) -> tuple[str, ...]:
        return tuple(
            item for item in self.gemini_fallback_models.split(",") if item
        )

    @property
    def openrouter_fallback_model_list(self) -> tuple[str, ...]:
        return tuple(
            item for item in self.openrouter_fallback_models.split(",") if item
        )

    def configured_ai_providers(self) -> tuple[str, ...]:
        """Провайдеры из цепочки, у которых заполнены ключи (не заглушки)."""
        configured: list[str] = []
        for provider in self.ai_providers:
            if (
                provider == "gemini"
                and not is_placeholder(self.gemini_api_key)
                and not is_placeholder(self.gemini_model)
            ):
                configured.append(provider)
            elif (
                provider == "cloudflare"
                and not is_placeholder(self.cloudflare_account_id)
                and not is_placeholder(self.cloudflare_api_token)
                and not is_placeholder(self.cloudflare_model)
            ):
                configured.append(provider)
            elif (
                provider == "openrouter"
                and not is_placeholder(self.openrouter_api_key)
                and not is_placeholder(self.openrouter_model)
            ):
                configured.append(provider)
            elif provider == "groq" and not is_placeholder(self.groq_api_key):
                configured.append(provider)
        return tuple(configured)

    def placeholder_fields(self) -> tuple[str, ...]:
        """Имена полей, где остались заглушки (для предупреждения в логах)."""
        fields = (
            "telegram_bot_token",
            "telegram_webhook_secret",
            "internal_tick_secret",
            "database_url",
            "gemini_api_key",
            "cloudflare_account_id",
            "cloudflare_api_token",
            "cloudflare_model",
            "openrouter_api_key",
            "groq_api_key",
        )
        names = [name for name in fields if is_placeholder(getattr(self, name))]
        if self.bootstrap_owner_telegram_id <= 0:
            names.append("bootstrap_owner_telegram_id")
        return tuple(names)

    def validate_for_runtime(self) -> None:
        """Проверить конфигурацию перед стартом. Ошибка не раскрывает значения."""
        if not self.is_strict:
            return

        problems: list[str] = []

        for name in (
            "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_WEBHOOK_SECRET",
            "INTERNAL_TICK_SECRET",
            "DATABASE_URL",
            "DATABASE_DIRECT_URL",
        ):
            value = getattr(self, name.lower())
            if is_placeholder(value):
                problems.append(f"{name}: не задано (осталась заглушка)")

        if not is_placeholder(self.telegram_bot_token) and not TELEGRAM_TOKEN_PATTERN.match(
            self.telegram_bot_token.strip()
        ):
            problems.append("TELEGRAM_BOT_TOKEN: неверный формат (ожидается <bot_id>:<token>)")

        if not is_placeholder(self.telegram_webhook_secret):
            secret = self.telegram_webhook_secret
            if not SECRET_TOKEN_PATTERN.match(secret) or len(secret) < MIN_PRODUCTION_SECRET_LENGTH:
                problems.append(
                    "TELEGRAM_WEBHOOK_SECRET: нужна строка A-Za-z0-9_- длиной не менее 32 символов"
                )

        if not is_placeholder(self.internal_tick_secret):
            secret = self.internal_tick_secret
            if not SECRET_TOKEN_PATTERN.match(secret) or len(secret) < MIN_PRODUCTION_SECRET_LENGTH:
                problems.append(
                    "INTERNAL_TICK_SECRET: нужна строка A-Za-z0-9_- длиной не менее 32 символов"
                )

        if self.bootstrap_owner_telegram_id <= 0:
            problems.append("BOOTSTRAP_OWNER_TELEGRAM_ID: не задан Telegram ID владельца")

        if not self.app_base_url.startswith("https://"):
            problems.append("APP_BASE_URL: в production/staging нужен https:// URL")

        if self.ai_enabled and self.ai_providers and not self.configured_ai_providers():
            problems.append(
                "AI_ENABLED=true, но ни один провайдер из AI_PROVIDER_CHAIN не настроен"
            )

        if problems:
            raise ConfigurationError("Проверьте настройки: " + "; ".join(problems))

    # ---------- URL для подключения ----------

    @property
    def sqlalchemy_database_url(self) -> str:
        return to_asyncpg_url(self.database_url)

    @property
    def sqlalchemy_direct_url(self) -> str:
        return to_asyncpg_url(self.database_direct_url)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
