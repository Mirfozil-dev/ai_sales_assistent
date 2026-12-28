"""Состояния диалога (flow_state) и режим обработки (bot/human).

Полный закрытый перечень из документа 02; расширяется миграцией и кодом.
"""

from __future__ import annotations

from enum import StrEnum


class FlowState(StrEnum):
    LANGUAGE = "language"
    IDLE = "idle"
    BROWSING = "browsing"
    CART = "cart"
    CHOOSING_DATE = "choosing_date"
    CHOOSING_FULFILLMENT = "choosing_fulfillment"
    ENTERING_LOCATION = "entering_location"
    ENTERING_PHONE = "entering_phone"
    REVIEWING_DRAFT = "reviewing_draft"
    AWAITING_ADMIN_APPROVAL = "awaiting_admin_approval"
    AWAITING_CUSTOMER_ACCEPTANCE = "awaiting_customer_acceptance"
    SUPPORT = "support"


class HandlingMode(StrEnum):
    BOT = "bot"
    HUMAN = "human"


FLOW_STATES: tuple[str, ...] = tuple(state.value for state in FlowState)
