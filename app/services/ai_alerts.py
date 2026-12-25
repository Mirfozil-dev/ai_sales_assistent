"""Уведомление администраторов о полном отказе AI (без текстов клиентов).

Уведомление отправляется предохранителем не чаще одного раза на окно
``AI_ALERT_WINDOW_SECONDS`` (дедупликация в ``ai_runtime_state['__all__']``).
Получают активные Owner/Admin с правом ``settings.manage`` — каждый на своём
языке; если bootstrap-владелец ещё не заведён в ``admin_users``, он получает
сообщение на языке по умолчанию (``ru``). В тексте только список провайдеров
и кнопка «Состояние системы» (``adm:health``); причины сбоя и ключи не
передаются.
"""

from __future__ import annotations

import html
import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.ai.guard import ProviderNotifier
from app.channels.base import MessagingPort, OutboundMessage
from app.channels.telegram.keyboards import ADMIN_HEALTH_CALLBACK
from app.db.models.admins import AdminRole, AdminUser
from app.db.repositories.admin_users import AdminUserRepository
from app.domain.admins.permissions import Permission, has_permission
from app.i18n.translator import (
    FALLBACK_LOCALE,
    SUPPORTED_LOCALES,
    Translator,
    get_translator,
)

logger = logging.getLogger(__name__)

ALL_OPEN_DEDUP_KEY = "ai:all_open_alert"
# Bootstrap-владелец создаётся с языком ru (см. ensure_bootstrap_owner).
BOOTSTRAP_OWNER_LOCALE = "ru"


def _admin_locale(language_code: str | None) -> str:
    if language_code in SUPPORTED_LOCALES:
        return language_code
    return FALLBACK_LOCALE


def admin_recipients(
    rows: list[tuple[AdminUser, AdminRole]], bootstrap_owner_telegram_id: int
) -> dict[int, str]:
    """Telegram ID → язык: активные Owner/Admin + bootstrap-владелец."""
    recipients: dict[int, str] = {}
    for admin, role in rows:
        if not admin.is_active or admin.telegram_user_id <= 0:
            continue
        if not has_permission(role.code, Permission.SETTINGS_MANAGE):
            continue
        recipients[admin.telegram_user_id] = _admin_locale(admin.language_code)
    if (
        bootstrap_owner_telegram_id > 0
        and bootstrap_owner_telegram_id not in recipients
    ):
        recipients[bootstrap_owner_telegram_id] = BOOTSTRAP_OWNER_LOCALE
    return recipients


def make_admin_notifier(
    session_factory: async_sessionmaker[AsyncSession],
    messaging: MessagingPort,
    *,
    translator: Translator | None = None,
    bootstrap_owner_telegram_id: int = 0,
) -> ProviderNotifier:
    """Notifier для ``AiUsageGuard``: одно сообщение каждому админу на окно."""
    t = translator or get_translator()

    async def notify(providers: tuple[str, ...]) -> None:
        providers_text = html.escape(", ".join(providers) or "—", quote=False)
        async with session_factory() as session:
            rows = await AdminUserRepository(session).list_with_roles()
        recipients = admin_recipients(rows, bootstrap_owner_telegram_id)
        for chat_id, locale in recipients.items():
            text = t.t(locale, "admin.ai_alert.all_open", providers=providers_text)
            keyboard = {
                "inline_keyboard": [
                    [
                        {
                            "text": t.t(locale, "admin.health"),
                            "callback_data": ADMIN_HEALTH_CALLBACK,
                        }
                    ]
                ]
            }
            try:
                await messaging.send_text(
                    OutboundMessage(
                        chat_id=chat_id,
                        text=text,
                        kind="text",
                        reply_markup=keyboard,
                        dedup_key=ALL_OPEN_DEDUP_KEY,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - сбой одному не мешает другим
                logger.warning(
                    "ai_alert_notify_failed",
                    extra={"error_type": type(exc).__name__},
                )

    return notify


__all__ = [
    "ALL_OPEN_DEDUP_KEY",
    "admin_recipients",
    "make_admin_notifier",
]
