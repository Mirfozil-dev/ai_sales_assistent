#!/usr/bin/env python3
"""Шифрованный бэкап PostgreSQL (Neon direct URL) и восстановление из него.

Запуск:
    python scripts/backup.py
    python scripts/backup.py --out-dir backups
    python scripts/backup.py --restore backups/samsa-YYYYMMDD-HHMMSS.dump.age \
        --identity ~/age-backup-key.txt \
        --target-url postgresql://user:pass@localhost:5432/samsa_restore

Переменные окружения:
    DATABASE_DIRECT_URL   direct URL Neon (не pooled) — источник дампа
    BACKUP_AGE_RECIPIENT  публичный ключ ``age1...`` (приватный ключ офлайн)
    BACKUP_AGE_IDENTITY   путь к приватному ключу (для ``--restore``)

Дамп: ``pg_dump --format=custom --compress=9 --no-owner --no-privileges``,
затем шифрование ``age -r <recipient>``. Файл получает права 0600 и имя
``<prefix>-YYYYMMDD-HHMMSS.dump.age``. URL и ключи не печатаются.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

DEFAULT_PREFIX = "samsa"
DEFAULT_KEEP_DAILY = 14
DEFAULT_KEEP_WEEKLY = 8
DEFAULT_OUT_DIR = "backups"


class BackupError(RuntimeError):
    """Ошибка резервного копирования/восстановления (без секретов в тексте)."""


def to_libpq_url(url: str) -> str:
    """Преобразовать SQLAlchemy URL (``postgresql+asyncpg://``) в libpq URL."""
    cleaned = url.strip()
    parts = urlsplit(cleaned)
    scheme = parts.scheme.split("+", 1)[0]
    if scheme not in {"postgresql", "postgres"} or not parts.netloc:
        raise BackupError(
            "URL базы должен начинаться с postgresql:// или postgresql+asyncpg://"
        )
    return urlunsplit((scheme, parts.netloc, parts.path, parts.query, parts.fragment))


def backup_filename(
    moment: datetime, *, prefix: str = DEFAULT_PREFIX, encrypted: bool = True
) -> str:
    stamp = moment.astimezone(UTC).strftime("%Y%m%d-%H%M%S")
    suffix = ".dump.age" if encrypted else ".dump"
    return f"{prefix}-{stamp}{suffix}"


def parse_backup_timestamp(
    name: str, *, prefix: str = DEFAULT_PREFIX
) -> datetime | None:
    pattern = re.compile(
        rf"^{re.escape(prefix)}-(\d{{8}})-(\d{{6}})\.dump(?:\.age)?$"
    )
    match = pattern.match(name)
    if match is None:
        return None
    try:
        return datetime.strptime(
            f"{match.group(1)}-{match.group(2)}", "%Y%m%d-%H%M%S"
        ).replace(tzinfo=UTC)
    except ValueError:
        return None


def select_retention(
    names: list[str],
    *,
    prefix: str = DEFAULT_PREFIX,
    keep_daily: int = DEFAULT_KEEP_DAILY,
    keep_weekly: int = DEFAULT_KEEP_WEEKLY,
) -> tuple[set[str], set[str]]:
    """Разделить файлы бэкапа на ``(оставить, удалить)``.

    Оставляем самый свежий файл за каждый из ``keep_daily`` последних дней
    (UTC) и самый свежий файл за каждую из ``keep_weekly`` последних
    ISO-недель. Посторонние файлы не трогаем.
    """
    parsed: list[tuple[str, datetime]] = []
    for name in names:
        moment = parse_backup_timestamp(name, prefix=prefix)
        if moment is not None:
            parsed.append((name, moment))
    parsed.sort(key=lambda item: (item[1], item[0]), reverse=True)

    keep: set[str] = set()
    if keep_daily > 0:
        seen_days: set[str] = set()
        for name, moment in parsed:
            day = moment.date().isoformat()
            if day in seen_days:
                continue  # в один день — только самый свежий файл
            if len(seen_days) >= keep_daily:
                continue
            seen_days.add(day)
            keep.add(name)
    if keep_weekly > 0:
        seen_weeks: set[tuple[int, int]] = set()
        for name, moment in parsed:
            iso = moment.isocalendar()
            week = (iso.year, iso.week)
            if week in seen_weeks:
                continue  # в одну неделю — только самый свежий файл
            if len(seen_weeks) >= keep_weekly:
                continue
            seen_weeks.add(week)
            keep.add(name)
    matched = {name for name, _ in parsed}
    return keep, matched - keep


def prune_backups(
    directory: Path,
    *,
    prefix: str = DEFAULT_PREFIX,
    keep_daily: int = DEFAULT_KEEP_DAILY,
    keep_weekly: int = DEFAULT_KEEP_WEEKLY,
) -> list[str]:
    if not directory.is_dir():
        return []
    names = [entry.name for entry in directory.iterdir() if entry.is_file()]
    _, remove = select_retention(
        names, prefix=prefix, keep_daily=keep_daily, keep_weekly=keep_weekly
    )
    for name in sorted(remove):
        (directory / name).unlink(missing_ok=True)
    return sorted(remove)


def _run(command: list[str], *, what: str) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(  # noqa: S603 - фиксированные бинарники, без shell
            command,
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError as exc:
        raise BackupError(f"{what}: не удалось запустить ({type(exc).__name__})") from exc
    if result.returncode != 0:
        # stderr от pg_dump/age не содержит пароля БД, но не дублируем его целиком.
        tail = (result.stderr or "").strip().splitlines()[-1:] or [""]
        raise BackupError(
            f"{what}: код {result.returncode}: {tail[0][:300]}"
        )
    return result


def make_backup(
    *,
    database_url: str,
    out_dir: Path,
    prefix: str = DEFAULT_PREFIX,
    age_recipient: str | None = None,
    no_encrypt: bool = False,
    keep_daily: int = DEFAULT_KEEP_DAILY,
    keep_weekly: int = DEFAULT_KEEP_WEEKLY,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Снять custom-формат дамп, зашифровать ``age`` и применить ретенцию."""
    if not database_url or not database_url.strip():
        raise BackupError("DATABASE_DIRECT_URL не задан")
    if not no_encrypt and not (age_recipient and age_recipient.strip()):
        raise BackupError(
            "BACKUP_AGE_RECIPIENT (публичный ключ age) не задан; "
            "для локальной проверки без шифрования используйте --no-encrypt"
        )
    if shutil.which("pg_dump") is None:
        raise BackupError("pg_dump не найден в PATH (установите postgresql-client)")
    if not no_encrypt and shutil.which("age") is None:
        raise BackupError("age не найден в PATH (установите age)")
    libpq_url = to_libpq_url(database_url)
    moment = (now or datetime.now(UTC)).astimezone(UTC)
    encrypted = not no_encrypt
    final_name = backup_filename(moment, prefix=prefix, encrypted=encrypted)
    out_dir.mkdir(parents=True, exist_ok=True)
    final_path = out_dir / final_name
    part_path = out_dir / f".{final_name}.part"
    temp_dump = out_dir / f".{final_name}.dump.part"

    # 1. Дамп в custom-формате (внутреннее сжатие -Z 9) во временный файл.
    _run(
        [
            "pg_dump",
            "--format=custom",
            "--compress=9",
            "--no-owner",
            "--no-privileges",
            f"--file={temp_dump}",
            f"--dbname={libpq_url}",
        ],
        what="pg_dump",
    )
    try:
        if encrypted:
            assert age_recipient is not None
            _run(
                [
                    "age",
                    "--recipient",
                    age_recipient.strip(),
                    "--output",
                    str(part_path),
                    str(temp_dump),
                ],
                what="age",
            )
        else:
            temp_dump.replace(part_path)
        os.chmod(part_path, 0o600)
        part_path.replace(final_path)
    except Exception:
        part_path.unlink(missing_ok=True)
        raise
    finally:
        temp_dump.unlink(missing_ok=True)

    removed: list[str] = []
    if keep_daily > 0 or keep_weekly > 0:
        removed = prune_backups(
            out_dir,
            prefix=prefix,
            keep_daily=keep_daily,
            keep_weekly=keep_weekly,
        )
    return {
        "file": final_name,
        "size_bytes": final_path.stat().st_size,
        "encrypted": encrypted,
        "removed": removed,
    }


def restore_backup(
    *,
    dump_path: Path,
    target_url: str,
    identity: str | None = None,
    allow_unencrypted: bool = False,
) -> dict[str, Any]:
    """Расшифровать (если нужно) и восстановить дамп в пустую целевую БД.

    ``pg_restore --exit-on-error`` не удаляет существующие объекты: цель
    должна быть новым пустым проектом/базой. Это защищает рабочие данные.
    """
    if not dump_path.is_file():
        raise BackupError("Файл дампа не найден")
    if shutil.which("pg_restore") is None:
        raise BackupError("pg_restore не найден в PATH")
    target = to_libpq_url(target_url)
    encrypted = dump_path.name.endswith(".age")
    if encrypted:
        if not identity:
            raise BackupError("Для зашифрованного дампа нужен --identity или BACKUP_AGE_IDENTITY")
        if shutil.which("age") is None:
            raise BackupError("age не найден в PATH")
    elif not allow_unencrypted:
        raise BackupError(
            "Дамп не зашифрован; подтвердите --allow-unencrypted для локальной проверки"
        )

    temp_dir = Path(tempfile.mkdtemp(prefix="samsa-restore-"))
    try:
        temp_dump = temp_dir / "restore.dump"
        if encrypted:
            assert identity is not None
            _run(
                [
                    "age",
                    "--decrypt",
                    "--identity",
                    identity,
                    "--output",
                    str(temp_dump),
                    str(dump_path),
                ],
                what="age",
            )
        else:
            shutil.copyfile(dump_path, temp_dump)
        _run(
            [
                "pg_restore",
                "--no-owner",
                "--no-privileges",
                "--exit-on-error",
                f"--dbname={target}",
                str(temp_dump),
            ],
            what="pg_restore",
        )
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)
    return {"restored": dump_path.name, "encrypted": encrypted}


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Шифрованные бэкапы PostgreSQL (pg_dump + age) и восстановление"
    )
    parser.add_argument(
        "--out-dir",
        default=os.getenv("BACKUP_DIR", DEFAULT_OUT_DIR),
        help="каталог для дампов (по умолчанию backups/)",
    )
    parser.add_argument("--prefix", default=DEFAULT_PREFIX, help="префикс имён файлов")
    parser.add_argument(
        "--age-recipient",
        default=os.getenv("BACKUP_AGE_RECIPIENT"),
        help="публичный ключ age (или BACKUP_AGE_RECIPIENT)",
    )
    parser.add_argument(
        "--no-encrypt",
        action="store_true",
        help="только для локальной проверки: не шифровать дамп",
    )
    parser.add_argument(
        "--keep-daily", type=int, default=DEFAULT_KEEP_DAILY, help="сколько daily хранить"
    )
    parser.add_argument(
        "--keep-weekly", type=int, default=DEFAULT_KEEP_WEEKLY, help="сколько weekly хранить"
    )
    parser.add_argument("--database-url", default=None, help="переопределить DATABASE_DIRECT_URL")
    parser.add_argument("--restore", default=None, help="путь к дампу для восстановления")
    parser.add_argument("--identity", default=os.getenv("BACKUP_AGE_IDENTITY"))
    parser.add_argument("--target-url", default=None, help="URL пустой целевой БД для --restore")
    parser.add_argument(
        "--allow-unencrypted",
        action="store_true",
        help="разрешить восстановление незашифрованного локального дампа",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.restore:
            target = args.target_url or os.getenv("RESTORE_TARGET_URL")
            if not target:
                raise BackupError("Укажите --target-url для восстановления")
            result = restore_backup(
                dump_path=Path(args.restore),
                target_url=target,
                identity=args.identity,
                allow_unencrypted=args.allow_unencrypted,
            )
            print(f"Восстановление завершено: {result['restored']}")
            return 0

        database_url = args.database_url or os.getenv("DATABASE_DIRECT_URL") or ""
        result = make_backup(
            database_url=database_url,
            out_dir=Path(args.out_dir),
            prefix=args.prefix,
            age_recipient=args.age_recipient,
            no_encrypt=args.no_encrypt,
            keep_daily=args.keep_daily,
            keep_weekly=args.keep_weekly,
        )
        print(
            f"Бэкап готов: {result['file']} ({result['size_bytes']} байт, "
            f"encrypted={result['encrypted']}); удалено старых: "
            f"{len(result['removed'])}"
        )
        return 0
    except BackupError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
