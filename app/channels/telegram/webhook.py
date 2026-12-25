"""Обработка webhook: нормализация update, дедупликация, сценарий, outbox.

Без зависимостей от БД процессор работает как простой нормализатор (удобно
для юнит-тестов канала). В приложении он собирается с фабрикой сессий,
обработчиком сценариев и клиентом Telegram:

1. update регистрируется в ``telegram_updates`` (``processing`` + lease);
   ``done`` и живой ``processing`` — дубль, отвечаем 200 без действий;
2. в одной транзакции создаются клиент/чат/диалог, берётся lease диалога,
   выполняется сценарий и исходящие пишутся в ``outbound_messages`` с
   уникальным ``dedup_key``;
3. внешние вызовы (Telegram, ``answerCallbackQuery``) идут вне транзакции;
4. update помечается ``done``, lease диалога освобождается.

Временная ошибка до побочного эффекта (например, занятый lease диалога)
пробрасывается исключением: webhook-роут отвечает 5xx, Telegram повторяет
доставку, а ``telegram_updates`` защищает от повторного действия.
"""

from __future__ import annotations

import hmac
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx
from aiogram.types import Update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.base import EventType, InboundEvent, MessagingPort
from app.channels.telegram.client import TelegramAPIError
from app.channels.telegram.handlers import BotHandler, CallbackAnswer, ContactContext
from app.channels.telegram.normalize import normalize_update
from app.channels.telegram.types import AdminContext, DeliveryFollowUp
from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.conversations import (
    ConversationMessageRepository,
    ConversationRepository,
)
from app.db.repositories.customers import CustomerRepository
from app.db.repositories.outbox import OutboxRepository
from app.db.repositories.telegram_updates import TelegramUpdateRepository
from app.services.ai import DECISION_UNAVAILABLE, AiDecision, AiPendingRequest
from app.services.outbox import OutboxDeliverer

logger = logging.getLogger(__name__)

# Геолокация приходит как message.location, отдельный тип update не нужен.
ALLOWED_UPDATES: tuple[str, ...] = ("message", "callback_query")

EventHandler = Callable[[InboundEvent], Awaitable[None]]


class ConversationBusyError(RuntimeError):
    """Диалог занят другим обработчиком: webhook вернёт 5xx для повтора."""


def verify_webhook_secret(provided: str | None, expected: str) -> bool:
    """Сравнение X-Telegram-Bot-Api-Secret-Token за постоянное время."""
    if not provided or not expected:
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def event_dedup_key(event: InboundEvent) -> str:
    """Ключ дедупликации события: callback ID или чат/message_id."""
    if event.event_type is EventType.CALLBACK and event.callback_id:
        return f"tg:{event.bot_id}:cb:{event.callback_id}"
    kind = "edited" if event.event_type is EventType.MESSAGE_EDITED else "msg"
    message_id = event.external_message_id
    if message_id is None:  # pragma: no cover - у message/callback всегда есть id
        return f"tg:{event.bot_id}:{kind}:u:{event.update_id}"
    return f"tg:{event.bot_id}:{kind}:{event.external_chat_id}:{message_id}"


class WebhookProcessor:
    """Нормализует update и, если подключены зависимости, ведёт его по БД.

    ``on_event`` и режим без ``session_factory`` сохранены для тестов
    канального слоя и простых сценариев без персистентности.
    """

    def __init__(
        self,
        bot_id: int,
        on_event: EventHandler | None = None,
        *,
        session_factory: async_sessionmaker[AsyncSession] | None = None,
        messaging: MessagingPort | None = None,
        handler: BotHandler | None = None,
        lease_seconds: int = 30,
        bootstrap_owner_telegram_id: int = 0,
        ai_service: Any | None = None,
    ) -> None:
        self._bot_id = bot_id
        self._on_event = on_event
        self._session_factory = session_factory
        self._messaging = messaging
        self._handler = handler
        self._lease_seconds = lease_seconds
        self._bootstrap_owner_telegram_id = bootstrap_owner_telegram_id
        self._ai_service = ai_service

    @property
    def _db_enabled(self) -> bool:
        return (
            self._session_factory is not None
            and self._messaging is not None
            and self._handler is not None
        )

    async def process(self, update: Update) -> InboundEvent | None:
        event = normalize_update(update, bot_id=self._bot_id)
        if event is None:
            return None
        # Бот работает только в личных чатах; группы и каналы не обслуживаются.
        if not event.is_private_chat:
            return event
        if self._on_event is not None:
            await self._on_event(event)
        if self._db_enabled:
            await self._process_with_db(event)
        return event

    async def _process_with_db(self, event: InboundEvent) -> None:
        assert self._session_factory is not None
        assert self._messaging is not None
        assert self._handler is not None

        deferred: AiPendingRequest | None = None
        reply_offset = 0
        delivery_keys: list[str] = []
        reply_keys: list[str] = []
        callback_answer: CallbackAnswer | None = None
        delete_source_message = False
        conversation_id: Any = None
        customer_id: Any = None
        language_code: str | None = None

        # ---------- Фаза 1: дедупликация, сценарий и запись исходящих ----------
        async with self._session_factory() as session:
            updates = TelegramUpdateRepository(session)
            claim = await updates.claim(
                event.update_id,
                event_dedup_key(event),
                lease_seconds=self._lease_seconds,
            )
            if not claim.acquired:
                await session.rollback()
                logger.info(
                    "telegram_update_duplicate",
                    extra={"update_id": event.update_id, "reason": claim.reason},
                )
                return

            customers = CustomerRepository(session)
            customer = await customers.upsert_customer(
                telegram_user_id=event.external_user_id,
                username=event.username,
                first_name=event.first_name,
            )
            channel = await customers.upsert_channel(
                customer_id=customer.id,
                channel_type=event.channel_type.value,
                bot_id=event.bot_id,
                external_chat_id=event.external_chat_id,
                external_user_id=event.external_user_id,
            )
            conversations = ConversationRepository(session)
            conversation = await conversations.get_or_create(
                customer_id=customer.id,
                customer_channel_id=channel.id,
                channel_type=event.channel_type.value,
                bot_id=event.bot_id,
                external_chat_id=event.external_chat_id,
            )
            lease_acquired = await conversations.acquire_lease(
                conversation.id, lease_seconds=self._lease_seconds
            )
            if not lease_acquired:
                await updates.mark_failed(event.update_id, "conversation_busy")
                await session.commit()
                raise ConversationBusyError("conversation lease is busy")

            language_code = await customers.get_language_code(customer.id)

            if (
                self._bootstrap_owner_telegram_id > 0
                and event.external_user_id == self._bootstrap_owner_telegram_id
            ):
                await AdminUserRepository(session).ensure_bootstrap_owner(
                    self._bootstrap_owner_telegram_id,
                    display_name=event.first_name or "Owner",
                )

            admin_context: AdminContext | None = None
            admin_row = await AdminUserRepository(
                session
            ).get_with_role_by_telegram_id(event.external_user_id, active_only=True)
            if admin_row is not None:
                admin_user, admin_role = admin_row
                admin_context = AdminContext(
                    admin_id=admin_user.id,
                    role_code=admin_role.code,
                    language_code=admin_user.language_code,
                    display_name=admin_user.display_name,
                )

            contact = ContactContext(
                customer_id=customer.id,
                conversation_id=conversation.id,
                flow_state=conversation.flow_state,
                handling_mode=conversation.handling_mode,
                language_code=language_code,
                context=dict(conversation.context or {}),
                admin=admin_context,
            )
            outcome = await self._handler.handle(session, event, contact)
            delete_source_message = outcome.delete_source_message
            if event.event_type is not EventType.CALLBACK:
                await conversations.touch_last_customer_message(conversation.id)

            deferred = outcome.deferred_ai
            if deferred is not None and self._ai_service is None:
                # Без подключённого AI-сервиса детерминированная деградация.
                outcome = await self._handler.handle_ai_result(
                    session,
                    contact,
                    deferred,
                    AiDecision(kind=DECISION_UNAVAILABLE),
                )
                deferred = None

            outbox = OutboxRepository(session)
            for index, reply in enumerate(outcome.replies):
                key = f"update:{event.update_id}:{index}"
                await outbox.enqueue(
                    conversation_id=conversation.id,
                    dedup_key=key,
                    text=reply.text,
                    reply_markup=reply.reply_markup,
                    kind=reply.kind,
                )
                delivery_keys.append(key)
                reply_keys.append(key)
            # Кросс-чатовые уведомления (администраторам, клиенту) ставит
            # обработчик; доставляем их тем же проходом после commit-а.
            delivery_keys.extend(outcome.outbox_keys)
            reply_offset = len(outcome.replies)
            callback_answer = outcome.callback_answer
            if event.event_type is EventType.CALLBACK and callback_answer is None:
                callback_answer = CallbackAnswer()
            conversation_id = conversation.id
            customer_id = customer.id
            await session.commit()

        # ---------- Фаза 1b: AI-вызов вне транзакции и применение результата ----------
        if deferred is not None:
            decision = await self._decide_ai(deferred)
            async with self._session_factory() as session:
                conversation = await ConversationRepository(session).get(
                    conversation_id
                )
                if conversation is not None:
                    fresh_language = await CustomerRepository(session).get_language_code(
                        customer_id
                    )
                    follow_contact = ContactContext(
                        customer_id=customer_id,
                        conversation_id=conversation_id,
                        flow_state=conversation.flow_state,
                        handling_mode=conversation.handling_mode,
                        language_code=fresh_language or language_code,
                        context=dict(conversation.context or {}),
                    )
                    follow_up = await self._handler.handle_ai_result(
                        session, follow_contact, deferred, decision
                    )
                    outbox = OutboxRepository(session)
                    for index, reply in enumerate(follow_up.replies):
                        key = f"update:{event.update_id}:{reply_offset + index}"
                        await outbox.enqueue(
                            conversation_id=conversation_id,
                            dedup_key=key,
                            text=reply.text,
                            reply_markup=reply.reply_markup,
                            kind=reply.kind,
                        )
                        delivery_keys.append(key)
                        reply_keys.append(key)
                    delivery_keys.extend(follow_up.outbox_keys)
                await session.commit()

        # ---------- Фаза 2: ответ на callback и доставка исходящих ----------
        if event.event_type is EventType.CALLBACK and event.callback_id:
            answer = callback_answer or CallbackAnswer()
            await self._answer_callback(event.callback_id, answer)

        deliverer = OutboxDeliverer(self._session_factory, self._messaging)
        # «Закрыть» в админ-меню: удаляем сообщение, с кнопки которого пришёл
        # callback, чтобы меню исчезло из чата.
        if (
            delete_source_message
            and event.event_type is EventType.CALLBACK
            and event.external_message_id is not None
            and conversation_id is not None
        ):
            try:
                await deliverer.delete_message_for_conversation(
                    conversation_id, event.external_message_id
                )
            except Exception as exc:  # noqa: BLE001 - удаление не должно ломать update
                logger.warning(
                    "message_delete_failed",
                    extra={
                        "update_id": event.update_id,
                        "error_type": type(exc).__name__,
                    },
                )
        report = await deliverer.deliver_keys(delivery_keys)
        if report.failed or report.undeliverable or report.uncertain:
            logger.warning(
                "outbox_delivery_incomplete",
                extra={
                    "update_id": event.update_id,
                    "sent": report.sent,
                    "failed": report.failed,
                    "undeliverable": report.undeliverable,
                    "uncertain": report.uncertain,
                },
            )
        combined_results = dict(report.results)
        if outcome.delivery_followups:
            follow_keys = await self._enqueue_followups(
                outcome.delivery_followups, report.results
            )
            if follow_keys:
                follow_report = await deliverer.deliver_keys(follow_keys)
                combined_results.update(follow_report.results)

        # После успешной отправки нового экрана убираем прежние сообщения-меню
        # с inline-кнопками, чтобы в чате не копились устаревшие кнопки.
        if conversation_id is not None and any(
            combined_results.get(key) == "sent" for key in reply_keys
        ):
            try:
                await deliverer.cleanup_menu_messages(
                    conversation_id, keep_keys=reply_keys
                )
            except Exception as exc:  # noqa: BLE001 - очистка не должна ломать update
                logger.warning(
                    "menu_cleanup_failed",
                    extra={
                        "update_id": event.update_id,
                        "error_type": type(exc).__name__,
                    },
                )

        # ---------- Фаза 3: update done и освобождение lease диалога ----------
        async with self._session_factory() as session:
            await TelegramUpdateRepository(session).mark_done(event.update_id)
            await ConversationRepository(session).release_lease(conversation_id)
            await session.commit()

    async def _enqueue_followups(
        self,
        followups: list[DeliveryFollowUp],
        results: dict[str, str],
    ) -> list[str]:
        """Поставить в outbox сообщения по фактическому статусу доставки.

        Relay-ответ клиенту и уведомление администратору о результате
        (``sent``/``undeliverable``) разделены, чтобы внешний вызов не шёл
        внутри транзакции, а статус в ``conversation_messages`` совпадал с
        фактической доставкой.
        """
        assert self._session_factory is not None
        keys: list[str] = []
        async with self._session_factory() as session:
            outbox = OutboxRepository(session)
            messages = ConversationMessageRepository(session)
            for followup in followups:
                status = results.get(followup.trigger_key)
                if status == "sent":
                    text = followup.sent_text
                elif status == "undeliverable":
                    text = followup.undeliverable_text
                else:
                    text = followup.failed_text
                await outbox.enqueue(
                    conversation_id=followup.conversation_id,
                    dedup_key=followup.dedup_key,
                    text=text,
                    reply_markup=followup.reply_markup,
                )
                if followup.conversation_message_id is not None:
                    await messages.set_delivery_status(
                        followup.conversation_message_id,
                        status=status or "failed",
                    )
                keys.append(followup.dedup_key)
            await session.commit()
        return keys

    async def _decide_ai(self, request: AiPendingRequest) -> AiDecision:
        assert self._ai_service is not None
        try:
            decision = await self._ai_service.decide(request)
        except Exception as exc:  # noqa: BLE001 - ошибка AI не должна ломать заказ
            logger.error(
                "ai_service_failed", extra={"error_type": type(exc).__name__}
            )
            return AiDecision(kind=DECISION_UNAVAILABLE)
        if not isinstance(decision, AiDecision):
            logger.error("ai_service_invalid_decision")
            return AiDecision(kind=DECISION_UNAVAILABLE)
        return decision

    async def _answer_callback(self, callback_id: str, answer: CallbackAnswer) -> None:
        assert self._messaging is not None
        try:
            await self._messaging.answer_callback(
                callback_id, text=answer.text, show_alert=answer.show_alert
            )
        except (TelegramAPIError, httpx.HTTPError) as exc:
            # Ответ на callback не должен отменять уже совершённое действие.
            logger.warning(
                "callback_answer_failed", extra={"error_type": type(exc).__name__}
            )


# Реэкспорт для тестов и внешних обработчиков.
__all__ = [
    "ALLOWED_UPDATES",
    "ConversationBusyError",
    "EventHandler",
    "WebhookProcessor",
    "event_dedup_key",
    "verify_webhook_secret",
]
