"""Разбор JSON-объекта из текстового ответа AI-провайдера."""

from __future__ import annotations

import json
from typing import Any


def parse_json_object(raw_text: str) -> dict[str, Any] | None:
    """Разобрать JSON-объект; допускаем обёртку ```json ... ```."""
    text = raw_text.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None
