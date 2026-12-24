"""Уведомление владельца о полном отказе AI (без текстов клиентов).

Уведомление отправляется предохранителем не чаще одного раза на окно
``AI_ALERT_WINDOW_SECONDS`` (дедупликация в ``ai_runtime_state['__all__']``)
и только если настроен Telegram ID владельца.
"""

from __future__ import annotations

from app.ai.guard import ProviderNotifier
from app.channels.base import MessagingPort, OutboundMessage

ALL_OPEN_TEXT = (
    "⚠️ AI временно недоступен: все провайдеры ({providers}) открыты предохранителем. "
    "Клиенты могут оформить заказ кнопками; подробности — в логах сервиса."
)


def make_owner_notifier(
    messaging: MessagingPort, owner_telegram_id: int
) -> ProviderNotifier | None:
    if owner_telegram_id <= 0:
        return None

    async def notify(providers: tuple[str, ...]) -> None:
        text = ALL_OPEN_TEXT.format(providers=", ".join(providers) or "—")
        await messaging.send_text(
            OutboundMessage(
                chat_id=owner_telegram_id,
                text=text,
                kind="text",
                dedup_key="ai:all_open_alert",
            )
        )

    return notify
