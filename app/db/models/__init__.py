"""ORM-модели всех таблиц из docs/03-data-model.md.

Импорт этого модуля регистрирует таблицы в ``Base.metadata`` — это нужно
Alembic для autogenerate и тестам схемы.
"""

from app.db.models.admins import (
    AdminAuditLog,
    AdminReplySession,
    AdminRole,
    AdminUser,
    BusinessSetting,
)
from app.db.models.ai import (
    AiInteraction,
    AiRuntimeState,
    AiUsageDaily,
    AiUsageMinute,
)
from app.db.models.calendar import (
    DailyCapacity,
    DailyProductCapacity,
    PreorderCalendar,
    PreorderTimeSlot,
    ProductDailyStock,
)
from app.db.models.catalog import (
    KnowledgeEntry,
    KnowledgeTranslation,
    Product,
    ProductTranslation,
)
from app.db.models.conversations import (
    CallbackToken,
    Conversation,
    ConversationMessage,
    Direction,
    OutboundMessage,
    OutboundStatus,
    SenderType,
    TelegramUpdate,
    TelegramUpdateStatus,
)
from app.db.models.customers import (
    ConsentType,
    Customer,
    CustomerChannel,
    CustomerConsent,
    CustomerLanguagePreference,
    LanguageSource,
)
from app.db.models.delivery import (
    DeliveryTariff,
    DeliveryZone,
    DeliveryZoneArea,
)
from app.db.models.ordering import (
    Order,
    OrderItem,
    OrderNote,
    OrderStatusHistory,
    PaymentStatusHistory,
    SupportTicket,
    SupportTicketStatus,
)

__all__ = [
    "AdminAuditLog",
    "AdminReplySession",
    "AdminRole",
    "AdminUser",
    "AiInteraction",
    "AiRuntimeState",
    "AiUsageDaily",
    "AiUsageMinute",
    "BusinessSetting",
    "CallbackToken",
    "ConsentType",
    "Conversation",
    "ConversationMessage",
    "Customer",
    "CustomerChannel",
    "CustomerConsent",
    "CustomerLanguagePreference",
    "DailyCapacity",
    "DailyProductCapacity",
    "DeliveryTariff",
    "DeliveryZone",
    "DeliveryZoneArea",
    "Direction",
    "KnowledgeEntry",
    "KnowledgeTranslation",
    "LanguageSource",
    "Order",
    "OrderItem",
    "OrderNote",
    "OrderStatusHistory",
    "OutboundMessage",
    "OutboundStatus",
    "PaymentStatusHistory",
    "PreorderCalendar",
    "PreorderTimeSlot",
    "Product",
    "ProductDailyStock",
    "ProductTranslation",
    "SenderType",
    "SupportTicket",
    "SupportTicketStatus",
    "TelegramUpdate",
    "TelegramUpdateStatus",
]
