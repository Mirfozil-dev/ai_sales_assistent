from __future__ import annotations

import json
import logging
import sys

from app.logging_setup import JsonFormatter


def test_json_formatter_outputs_fields_and_hides_exception_text() -> None:
    try:
        raise RuntimeError("secret@example.com must not leak")
    except RuntimeError:
        exc_info = sys.exc_info()

    record = logging.LogRecord(
        name="app.test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="webhook_processing_failed",
        args=(),
        exc_info=exc_info,
    )
    record.fields = ["telegram_bot_token"]
    record.status_code = 503
    record.error_code = "unavailable"

    raw = JsonFormatter().format(record)
    payload = json.loads(raw)

    assert payload["level"] == "WARNING"
    assert payload["logger"] == "app.test"
    assert payload["event"] == "webhook_processing_failed"
    assert payload["error_type"] == "RuntimeError"
    assert payload["fields"] == ["telegram_bot_token"]
    assert payload["status_code"] == 503
    assert payload["error_code"] == "unavailable"
    assert "secret@example.com" not in raw
    assert "must not leak" not in raw
