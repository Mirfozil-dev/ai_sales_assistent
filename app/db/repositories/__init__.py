"""Репозитории персистентности: работают в рамках переданной AsyncSession."""

from app.db.repositories.admin_users import AdminUserRepository
from app.db.repositories.callback_tokens import CallbackTokenRepository, ConsumedToken
from app.db.repositories.conversations import (
    ConversationMessageRepository,
    ConversationRepository,
)
from app.db.repositories.customers import CustomerRepository
from app.db.repositories.maintenance import CleanupCounts, MaintenanceRepository
from app.db.repositories.outbox import OutboxRepository
from app.db.repositories.telegram_updates import (
    TelegramUpdateRepository,
    UpdateClaim,
)

__all__ = [
    "AdminUserRepository",
    "CallbackTokenRepository",
    "CleanupCounts",
    "ConsumedToken",
    "ConversationMessageRepository",
    "ConversationRepository",
    "CustomerRepository",
    "MaintenanceRepository",
    "OutboxRepository",
    "TelegramUpdateRepository",
    "UpdateClaim",
]
