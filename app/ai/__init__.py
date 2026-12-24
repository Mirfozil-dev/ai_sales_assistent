"""AI-слой: провайдеры, цепочка fallback, согласие и лимиты (подключается на этапе 7)."""

from app.ai.factory import build_ai_chain

__all__ = ["build_ai_chain"]
