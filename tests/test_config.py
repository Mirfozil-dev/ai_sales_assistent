from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import (
    ConfigurationError,
    Settings,
    is_placeholder,
    to_asyncpg_url,
)


def _production_kwargs(**overrides: object) -> dict[str, object]:
    values: dict[str, object] = {
        "_env_file": None,
        "environment": "production",
        "app_base_url": "https://samsa.example.onrender.com",
        "telegram_bot_token": "123456789:AAH-real-looking-token_value",
        "telegram_webhook_secret": "a" * 40,
        "internal_tick_secret": "b" * 40,
        "bootstrap_owner_telegram_id": 123456789,
        "database_url": "postgresql://user:pass@ep-test.neon.tech/samsa?sslmode=require",
        "database_direct_url": "postgresql://user:pass@ep-test.neon.tech/samsa?sslmode=require",
        "gemini_api_key": "real-gemini-key",
    }
    values.update(overrides)
    return values


def test_defaults_allow_local_start_with_placeholders() -> None:
    settings = Settings(_env_file=None)
    fields = settings.placeholder_fields()
    assert "telegram_bot_token" in fields
    assert "telegram_webhook_secret" in fields
    assert "bootstrap_owner_telegram_id" in fields
    assert settings.environment == "development"
    assert settings.is_strict is False
    settings.validate_for_runtime()  # локально заглушки допустимы


def test_is_placeholder() -> None:
    assert is_placeholder("replace-with-telegram-bot-token") is True
    assert is_placeholder("") is True
    assert is_placeholder(None) is True
    assert is_placeholder("123456789:AAH-real") is False


def test_to_asyncpg_url_normalizes_neon_url() -> None:
    raw = "postgres://user:pass@ep-test.neon.tech/samsa?sslmode=require&channel_binding=require"
    assert to_asyncpg_url(raw) == "postgresql+asyncpg://user:pass@ep-test.neon.tech/samsa?ssl=require"


def test_to_asyncpg_url_keeps_existing_params() -> None:
    raw = "postgresql://user:pass@localhost:5432/samsa?ssl=disable&application_name=bot"
    assert (
        to_asyncpg_url(raw)
        == "postgresql+asyncpg://user:pass@localhost:5432/samsa?ssl=disable&application_name=bot"
    )
    already = "postgresql+asyncpg://user:pass@localhost:5432/samsa"
    assert to_asyncpg_url(already) == already


def test_production_rejects_placeholders_without_leaking_values() -> None:
    settings = Settings(_env_file=None, environment="production", app_base_url="http://localhost:8000")
    with pytest.raises(ConfigurationError) as exc_info:
        settings.validate_for_runtime()
    message = str(exc_info.value)
    assert "TELEGRAM_BOT_TOKEN" in message
    assert "TELEGRAM_WEBHOOK_SECRET" in message
    assert "BOOTSTRAP_OWNER_TELEGRAM_ID" in message
    assert "APP_BASE_URL" in message
    assert "replace-with" not in message


def test_production_rejects_short_secrets_and_bad_token() -> None:
    settings = Settings(
        **_production_kwargs(
            telegram_bot_token="not-a-token",
            telegram_webhook_secret="short",
            internal_tick_secret="bad secret with spaces",
        )
    )
    with pytest.raises(ConfigurationError) as exc_info:
        settings.validate_for_runtime()
    message = str(exc_info.value)
    assert "TELEGRAM_BOT_TOKEN: неверный формат" in message
    assert "TELEGRAM_WEBHOOK_SECRET" in message
    assert "INTERNAL_TICK_SECRET" in message


def test_production_accepts_complete_configuration() -> None:
    settings = Settings(**_production_kwargs())
    settings.validate_for_runtime()


def test_production_requires_at_least_one_configured_ai_provider() -> None:
    settings = Settings(**_production_kwargs(gemini_api_key="replace-with-gemini-api-key"))
    with pytest.raises(ConfigurationError) as exc_info:
        settings.validate_for_runtime()
    assert "ни один провайдер" in str(exc_info.value)

    disabled = Settings(
        **_production_kwargs(gemini_api_key="replace-with-gemini-api-key", ai_enabled=False)
    )
    disabled.validate_for_runtime()


def test_configured_ai_providers_uses_chain_order() -> None:
    settings = Settings(
        _env_file=None,
        ai_provider_chain="gemini,cloudflare,openrouter,groq",
        gemini_api_key="replace-with-gemini-api-key",
        cloudflare_account_id="acc",
        cloudflare_api_token="token",
        cloudflare_model="model",
        openrouter_api_key="sk-or-real",
        openrouter_model="nvidia/nemotron-3.5-super-vl:free",
        groq_api_key="real-groq",
    )
    assert settings.configured_ai_providers() == ("cloudflare", "openrouter", "groq")


def test_default_chain_includes_openrouter_and_fallback_models_are_normalized() -> None:
    placeholder_keys = {
        "gemini_api_key": "replace-with-gemini-api-key",
        "cloudflare_account_id": "replace-with-cloudflare-account-id",
        "cloudflare_api_token": "replace-with-cloudflare-api-token",
        "cloudflare_model": "replace-with-cloudflare-model",
        "openrouter_api_key": "replace-with-openrouter-api-key",
        "groq_api_key": "replace-with-groq-api-key",
    }
    settings = Settings(_env_file=None, **placeholder_keys)
    assert settings.ai_providers == ("gemini", "cloudflare", "openrouter")
    assert settings.ai_provider_chain_version == "v2"
    assert "openrouter_api_key" in settings.placeholder_fields()
    assert settings.configured_ai_providers() == ()

    custom = Settings(
        _env_file=None,
        gemini_fallback_models=" model-a , model-b , model-a ,, ",
        openrouter_fallback_models=" vendor/x:free , vendor/y:free ",
    )
    assert custom.gemini_fallback_model_list == ("model-a", "model-b")
    assert custom.openrouter_fallback_model_list == ("vendor/x:free", "vendor/y:free")

    only_openrouter = Settings(
        _env_file=None,
        gemini_api_key="replace-with-gemini-api-key",
        openrouter_api_key="sk-or-real",
        openrouter_model="replace-with-openrouter-model",
    )
    assert only_openrouter.configured_ai_providers() == ()


def test_telegram_bot_id_from_token() -> None:
    settings = Settings(_env_file=None, telegram_bot_token="987654321:AAH-abc_DEF")
    assert settings.telegram_bot_id == 987654321
    placeholder = Settings(_env_file=None)
    assert placeholder.telegram_bot_id is None


def test_invalid_values_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, currency="USD")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, timezone="Mars/Olympus")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, ai_provider_chain="gemini,unknown")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="sqlite:///local.db")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, log_level="VERBOSE")


def test_direct_url_defaults_to_pooled_url() -> None:
    settings = Settings(_env_file=None, database_url="postgresql://u:p@h/db")
    assert settings.database_direct_url == "postgresql://u:p@h/db"
    assert settings.sqlalchemy_direct_url == "postgresql+asyncpg://u:p@h/db"
