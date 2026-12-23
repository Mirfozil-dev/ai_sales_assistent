"""Сгенерировать app/i18n/locales/{uz,ru,en,ar}.json из docs/11-content-and-translations.md.

Запуск:
    python scripts/sync_translations.py           # перезаписать локали
    python scripts/sync_translations.py --check   # только проверить актуальность
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "11-content-and-translations.md"
LOCALES_DIR = ROOT / "app" / "i18n" / "locales"
LOCALES = ("uz", "ru", "en", "ar")


def parse_doc(path: Path = DOC) -> dict[str, dict[str, str]]:
    catalogs: dict[str, dict[str, str]] = {locale: {} for locale in LOCALES}
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.startswith("| `"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 5:
            raise ValueError(f"строка {lineno}: ожидалось 5 колонок, получено {len(cells)}")
        key = cells[0].strip("`").strip()
        if not key:
            raise ValueError(f"строка {lineno}: пустой ключ")
        for locale, value in zip(LOCALES, cells[1:], strict=True):
            if not value:
                raise ValueError(f"строка {lineno}: пустое значение {key} ({locale})")
            if key in catalogs[locale]:
                raise ValueError(f"строка {lineno}: дубль ключа {key} ({locale})")
            catalogs[locale][key] = value
    return catalogs


def render(catalog: dict[str, str]) -> str:
    return json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Синхронизировать локали с docs/11")
    parser.add_argument("--check", action="store_true", help="не записывать, только проверить")
    args = parser.parse_args()

    catalogs = parse_doc()
    stale = False
    for locale in LOCALES:
        content = render(catalogs[locale])
        path = LOCALES_DIR / f"{locale}.json"
        if path.is_file() and path.read_text(encoding="utf-8") == content:
            continue
        stale = True
        if args.check:
            print(f"устарел: {path.relative_to(ROOT)}", file=sys.stderr)
        else:
            path.write_text(content, encoding="utf-8")
            print(f"записан: {path.relative_to(ROOT)} ({len(catalogs[locale])} ключей)")

    if args.check and stale:
        return 1
    if not stale:
        print("локали актуальны")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
