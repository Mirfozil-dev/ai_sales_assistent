"""Идемпотентная доставка исходящих сообщений из ``outbound_messages``.

Каждое сообщение сначала фиксируется в БД со своим ``dedup_key``
(``update:<update_id>:<index>``). Отправка в Telegram идёт вне транзакции:
1. ``pending → sending`` (короткая транзакция, фиксируется до внешнего вызова);
2. вызов ``MessagingPort.send_text``;
3. ``sending → sent`` с ``telegram_message_id`` либо ``failed`` /
   ``undeliverable`` / ``uncertain``.

Если процесс упал после фактической отправки, но до отметки ``sent``, при
повторе строка ``sending`` переводится в ``uncertain`` и автоматически
не переотправляется — лучше не продублировать ответ клиенту.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.channels.base import MessagingPort, OutboundMessage
from app.channels.telegram.client import TelegramAPIError
from app.db.models.conversations import (
    Conversation,
    OutboundStatus,
)
from app.db.models.conversations import OutboundMessage as OutboundMessageRow
from app.db.repositories.outbox import OutboxRepository

logger = logging.getLogger(__name__)

TELEGRAM_BLOCKED_CODE = 403


@dataclass(frozen=True, slots=True)
class DeliveryReport:
    sent: int = 0
    failed: int = 0
    undeliverable: int = 0
    uncertain: int = 0
    skipped: int = 0
    # dedup_key → итоговый статус доставки (для follow-up уведомлений).
    results: dict[str, str] = field(default_factory=dict)


class OutboxDeliverer:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        messaging: MessagingPort,
    ) -> None:
        self._session_factory = session_factory
        self._messaging = messaging

    async def deliver_update(self, update_id: int) -> DeliveryReport:
        """Доставить все ``pending``-сообщения конкретного update.

        ``sending``-строки, оставшиеся с прошлой попытки, помечаются
        ``uncertain`` и не переотправляются.
        """
        pending, results, uncertain = await self._prepare(update_id)
        return await self._deliver(pending, results, uncertain)

    async def deliver_keys(self, keys: Sequence[str]) -> DeliveryReport:
        """Доставить ``pending``-сообщения с указанными ``dedup_key``.

        Используется webhook-ом: в одну доставку попадают ответы текущего
        update и уведомления в другие чаты (администраторам, клиенту),
        поставленные в outbox тем же обработчиком.
        """
        if not keys:
            return DeliveryReport()
        pending, results, uncertain = await self._prepare_keys(keys)
        return await self._deliver(pending, results, uncertain)

    async def cleanup_menu_messages(
        self,
        conversation_id: uuid.UUID,
        *,
        keep_keys: Sequence[str] = (),
    ) -> int:
        """Удалить из чата прежние сообщения-меню с inline-кнопками.

        Вызывается после успешной отправки нового экрана: пользователь видит
        только актуальные кнопки, а старые карточки не копятся в переписке.
        Ошибки Telegram не отменяют уже выполненный сценарий; для 400/403
        строка помечается удалённой, чтобы не повторять заведомо неуспешный
        вызов при следующей навигации.
        """
        async with self._session_factory() as session:
            conversation = await session.get(Conversation, conversation_id)
            if conversation is None:  # pragma: no cover - FK гарантирует связь
                return 0
            chat_id = conversation.external_chat_id
            rows = await OutboxRepository(session).list_stale_menu_messages(
                conversation_id, exclude_keys=keep_keys
            )
            targets = [
                (row.id, row.telegram_message_id)
                for row in rows
                if row.telegram_message_id is not None
            ]
        deleted = 0
        for row_id, telegram_message_id in targets:
            try:
                await self._messaging.delete_message(chat_id, telegram_message_id)
            except TelegramAPIError as exc:
                logger.warning(
                    "menu_message_delete_failed",
                    extra={
                        "outbox_id": str(row_id),
                        "error_code": exc.error_code,
                    },
                )
                if exc.error_code not in (400, 403):
                    continue
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                logger.warning(
                    "menu_message_delete_failed",
                    extra={
                        "outbox_id": str(row_id),
                        "error_type": type(exc).__name__,
                    },
                )
                continue
            async with self._session_factory() as session:
                await OutboxRepository(session).mark_deleted(row_id)
                await session.commit()
            deleted += 1
        return deleted

    async def delete_message_for_conversation(
        self, conversation_id: uuid.UUID, telegram_message_id: int
    ) -> bool:
        """Удалить конкретное сообщение бота в чате диалога (кнопка «Закрыть»).

        Ошибки Telegram не отменяют уже выполненный сценарий; для 400/403
        строка outbox всё равно помечается удалённой, чтобы очистка меню
        не пыталась удалить её повторно.
        """
        async with self._session_factory() as session:
            conversation = await session.get(Conversation, conversation_id)
            if conversation is None:  # pragma: no cover - FK гарантирует связь
                return False
            chat_id = conversation.external_chat_id
        try:
            await self._messaging.delete_message(chat_id, telegram_message_id)
        except TelegramAPIError as exc:
            logger.warning(
                "message_delete_failed",
                extra={
                    "chat_id": chat_id,
                    "telegram_message_id": telegram_message_id,
                    "error_code": exc.error_code,
                },
            )
            if exc.error_code not in (400, 403):
                return False
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            logger.warning(
                "message_delete_failed",
                extra={
                    "chat_id": chat_id,
                    "telegram_message_id": telegram_message_id,
                    "error_type": type(exc).__name__,
                },
            )
            return False
        async with self._session_factory() as session:
            await OutboxRepository(session).mark_deleted_by_telegram_message(
                conversation_id, telegram_message_id
            )
            await session.commit()
        return True

    async def _deliver(
        self,
        pending: list[tuple[uuid.UUID, str]],
        results: dict[str, str],
        uncertain: int = 0,
    ) -> DeliveryReport:
        counters = {
            "sent": 0,
            "failed": 0,
            "undeliverable": 0,
            "uncertain": uncertain,
            "skipped": 0,
        }

        for message_id, dedup_key in pending:
            payload = await self._begin_sending(message_id)
            if payload is None:
                counters["skipped"] += 1
                results[dedup_key] = "skipped"
                continue
            outcome = await self._send(payload)
            await self._finish(message_id, outcome)
            status = outcome[0]
            counters[status] += 1
            results[dedup_key] = status

        return DeliveryReport(**counters, results=results)

    async def _prepare(
        self, update_id: int
    ) -> tuple[list[tuple[uuid.UUID, str]], dict[str, str], int]:
        """Отделить оставшиеся ``sending`` (→ ``uncertain``) от ``pending``."""
        async with self._session_factory() as session:
            repo = OutboxRepository(session)
            rows = await repo.list_for_update(update_id)
            pending, results, uncertain = await self._classify(rows, repo)
            await session.commit()
        return pending, results, uncertain

    async def _prepare_keys(
        self, keys: Sequence[str]
    ) -> tuple[list[tuple[uuid.UUID, str]], dict[str, str], int]:
        async with self._session_factory() as session:
            repo = OutboxRepository(session)
            rows = await repo.list_for_keys(keys)
            pending, results, uncertain = await self._classify(rows, repo)
            await session.commit()
        return pending, results, uncertain

    async def _classify(
        self, rows: Sequence[OutboundMessageRow], repo: OutboxRepository
    ) -> tuple[list[tuple[uuid.UUID, str]], dict[str, str], int]:
        pending: list[tuple[uuid.UUID, str]] = []
        results: dict[str, str] = {}
        stale = 0
        for row in rows:
            if row.status is OutboundStatus.SENDING:
                await repo.mark_status(
                    row.id, OutboundStatus.UNCERTAIN, error_code="stale_sending"
                )
                logger.warning(
                    "outbox_stale_sending_marked_uncertain",
                    extra={"outbox_id": str(row.id)},
                )
                results[row.dedup_key] = "uncertain"
                stale += 1
            elif row.status is OutboundStatus.PENDING:
                pending.append((row.id, row.dedup_key))
            else:
                results[row.dedup_key] = row.status.value
        return pending, results, stale

    async def _begin_sending(self, message_id: uuid.UUID) -> OutboundMessage | None:
        """Атомарно перевести ``pending → sending`` и вернуть payload."""
        async with self._session_factory() as session:
            repo = OutboxRepository(session)
            attempts = await repo.mark_sending(message_id)
            if attempts is None:
                await session.rollback()
                return None
            row = await session.get(OutboundMessageRow, message_id)
            if row is None:  # pragma: no cover - строка только что обновлена
                await session.rollback()
                return None
            conversation = await session.get(Conversation, row.conversation_id)
            if conversation is None:  # pragma: no cover - FK гарантирует связь
                await session.rollback()
                return None
            payload = OutboundMessage(
                chat_id=conversation.external_chat_id,
                text=row.text_content,
                kind=row.kind,
                reply_markup=row.reply_markup,
                dedup_key=row.dedup_key,
            )
            await session.commit()
            return payload

    async def _send(self, payload: OutboundMessage) -> tuple[str, int | None, str | None]:
        """Выполнить внешнюю отправку и классифицировать результат.

        Возвращает ``(status, telegram_message_id, error_code)``. Неожиданные
        исключения не глотаем: транзакция со статусом ``sending`` уже
        зафиксирована, поэтому при повторе сообщение станет ``uncertain``.
        """
        try:
            sent = await self._messaging.send_text(payload)
        except TelegramAPIError as exc:
            code = f"telegram_{exc.error_code}"
            if exc.error_code == TELEGRAM_BLOCKED_CODE:
                logger.info("outbox_undeliverable", extra={"outbox_dedup_key": payload.dedup_key})
                return ("undeliverable", None, code)
            logger.warning(
                "outbox_failed",
                extra={"outbox_dedup_key": payload.dedup_key, "error_code": code},
            )
            return ("failed", None, code)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            error_type = type(exc).__name__
            logger.warning(
                "outbox_uncertain",
                extra={"outbox_dedup_key": payload.dedup_key, "error_type": error_type},
            )
            return ("uncertain", None, error_type)
        return ("sent", sent.message_id, None)

    async def _finish(
        self,
        message_id: uuid.UUID,
        outcome: tuple[str, int | None, str | None],
    ) -> None:
        status, telegram_message_id, error_code = outcome
        async with self._session_factory() as session:
            repo = OutboxRepository(session)
            if status == "sent" and telegram_message_id is not None:
                await repo.mark_sent(message_id, telegram_message_id=telegram_message_id)
            else:
                await repo.mark_status(
                    message_id,
                    OutboundStatus(status),
                    error_code=error_code,
                )
            await session.commit()
