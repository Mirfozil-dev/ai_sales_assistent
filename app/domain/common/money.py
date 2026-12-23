"""Деньги: только Decimal, два знака после точки, валюта EGP."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

CURRENCY = "EGP"
TWO_PLACES = Decimal("0.01")
ZERO = Decimal("0.00")


def quantize_money(amount: Decimal) -> Decimal:
    """Округлить сумму до двух знаков (банковское округление не используем)."""
    return amount.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)
