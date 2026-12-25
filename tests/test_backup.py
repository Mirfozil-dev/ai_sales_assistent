"""Тесты скрипта шифрованных бэкапов ``scripts/backup.py`` (без реального pg_dump)."""

from __future__ import annotations

import importlib.util
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "backup.py"


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("backup_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


backup = _load()


def test_to_libpq_url_strips_asyncpg_driver() -> None:
    url = "postgresql+asyncpg://user:secret@ep-x.neon.tech/neondb?sslmode=require"
    assert (
        backup.to_libpq_url(url)
        == "postgresql://user:secret@ep-x.neon.tech/neondb?sslmode=require"
    )
    assert backup.to_libpq_url("postgres://u:p@h/db") == "postgres://u:p@h/db"
    with pytest.raises(backup.BackupError):
        backup.to_libpq_url("sqlite:///tmp/x.db")


def test_backup_filename_uses_utc_and_extension() -> None:
    moment = datetime(2026, 12, 24, 23, 5, 9, tzinfo=UTC)
    assert backup.backup_filename(moment) == "samsa-20261224-230509.dump.age"
    assert backup.backup_filename(moment, encrypted=False) == "samsa-20261224-230509.dump"


def test_select_retention_keeps_latest_daily_and_weekly() -> None:
    start = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
    names = [
        backup.backup_filename(start + timedelta(days=offset)) for offset in range(70)
    ]
    # Второй файл за последний день — самый свежий, должен остаться он.
    old_same_day = names[-1]
    newer_same_day = backup.backup_filename(
        start + timedelta(days=69, hours=1), encrypted=True
    )
    names.append(newer_same_day)
    noise = ["notes.txt", "samsa-manual.dump.age", "other-20260101-030000.dump.age"]

    keep, remove = backup.select_retention(
        names + noise, keep_daily=14, keep_weekly=8
    )
    assert noise  # посторонние файлы не попадают в удаление
    assert not (set(noise) & remove)
    assert newer_same_day in keep
    # Старый файл за тот же день вытеснен более свежим.
    assert old_same_day not in keep and old_same_day in remove
    # 14 последних дней сохранены (по одному файлу на день).
    kept_dates = {backup.parse_backup_timestamp(n).date() for n in keep}
    assert start.date() + timedelta(days=56) in kept_dates  # начало 14-дневного окна
    assert start.date() + timedelta(days=55) not in kept_dates
    assert backup.backup_filename(start) in remove
    # Всего удалено: 70 старых дневных файлов + один старый файл последнего дня
    # минус 14 daily и 8 weekly (пересекаются).
    assert len(keep) + len(remove) == len(names)
    assert len(keep) < 14 + 8
    assert len(remove) > 50


def test_select_retention_only_weekly_when_daily_disabled() -> None:
    start = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
    names = [backup.backup_filename(start + timedelta(days=d)) for d in range(21)]
    keep, remove = backup.select_retention(names, keep_daily=0, keep_weekly=2)
    assert keep == {names[20], names[17]}  # Jan 21 и Jan 18 — свежие за 2 недели
    assert len(remove) == 19


def test_prune_backups_removes_only_old_matching_files(tmp_path: Path) -> None:
    start = datetime(2026, 1, 1, 3, 0, tzinfo=UTC)
    for offset in range(20):
        name = backup.backup_filename(start + timedelta(days=offset))
        (tmp_path / name).write_bytes(b"x")
    (tmp_path / "keep-me.txt").write_text("not a backup")

    removed = backup.prune_backups(tmp_path, keep_daily=5, keep_weekly=0)
    assert len(removed) == 15
    remaining = sorted(p.name for p in tmp_path.iterdir())
    assert "keep-me.txt" in remaining
    assert len(remaining) == 6
    assert backup.backup_filename(start + timedelta(days=19)) in remaining


def _write_fake_tool(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def test_make_backup_encrypts_and_removes_temp_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "pg_dump_args.txt"
    _write_fake_tool(
        bin_dir / "pg_dump",
        'printf "%s\\n" "$@" > "$FAKE_CALLS_LOG"\n'
        'for arg in "$@"; do case "$arg" in --file=*) out="${arg#--file=}" ;; esac; done\n'
        'printf "FAKE-DUMP-DATA" > "$out"',
    )
    _write_fake_tool(
        bin_dir / "age",
        'out=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in --output) out="$2"; shift 2 ;; *) in="$1"; shift ;; esac\n'
        'done\n'
        'printf "ENCRYPTED:" > "$out"\n'
        'cat "$in" >> "$out"',
    )
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_CALLS_LOG", str(calls))

    out_dir = tmp_path / "backups"
    result = backup.make_backup(
        database_url="postgresql+asyncpg://u:p@localhost:5432/samsa",
        out_dir=out_dir,
        age_recipient="age1testrecipient",
        now=datetime(2026, 12, 24, 11, 0, tzinfo=UTC),
    )
    assert result["file"] == "samsa-20261224-110000.dump.age"
    assert result["encrypted"] is True
    assert result["removed"] == []
    target = out_dir / "samsa-20261224-110000.dump.age"
    assert target.read_bytes() == b"ENCRYPTED:FAKE-DUMP-DATA"
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert [p.name for p in out_dir.iterdir()] == [target.name]
    args = calls.read_text().splitlines()
    assert "--format=custom" in args
    assert "--compress=9" in args
    assert "--no-owner" in args
    assert "--no-privileges" in args
    assert "--dbname=postgresql://u:p@localhost:5432/samsa" in args
    assert "age1testrecipient" not in " ".join(args)


def test_make_backup_validates_recipient_and_cleans_up_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(backup.BackupError):
        backup.make_backup(
            database_url="postgresql+asyncpg://u:p@localhost:5432/samsa",
            out_dir=tmp_path,
            age_recipient=None,
        )

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _write_fake_tool(bin_dir / "pg_dump", "echo 'pg_dump failed: boom' >&2\nexit 3")
    _write_fake_tool(bin_dir / "age", "exit 99")
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    out_dir = tmp_path / "backups"
    with pytest.raises(backup.BackupError) as exc_info:
        backup.make_backup(
            database_url="postgresql://u:p@localhost:5432/samsa",
            out_dir=out_dir,
            age_recipient="age1testrecipient",
        )
    assert "pg_dump" in str(exc_info.value)
    assert "AGE-SECRET" not in str(exc_info.value)
    assert list(out_dir.iterdir()) == []


def test_restore_backup_decrypts_and_requires_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    args_log = tmp_path / "age_args.txt"
    restore_log = tmp_path / "pg_restore_args.txt"
    _write_fake_tool(
        bin_dir / "age",
        'printf "%s\\n" "$@" > "$FAKE_AGE_LOG"\n'
        'out=""\n'
        'while [ $# -gt 0 ]; do\n'
        '  case "$1" in --output) out="$2"; shift 2 ;; *) shift ;; esac\n'
        'done\n'
        'printf "DECRYPTED-DUMP" > "$out"',
    )
    _write_fake_tool(
        bin_dir / "pg_restore",
        'printf "%s\\n" "$@" > "$FAKE_RESTORE_LOG"\n'
        'cat "$4" >/dev/null 2>&1 || true',
    )
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")
    monkeypatch.setenv("FAKE_AGE_LOG", str(args_log))
    monkeypatch.setenv("FAKE_RESTORE_LOG", str(restore_log))

    encrypted = tmp_path / "samsa-20261224-110000.dump.age"
    encrypted.write_bytes(b"ciphertext")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(
            dump_path=encrypted,
            target_url="postgresql://u:p@localhost:5432/restore_db",
            identity=None,
        )

    result = backup.restore_backup(
        dump_path=encrypted,
        target_url="postgresql://u:p@localhost:5432/restore_db",
        identity="/offline/key.txt",
    )
    assert result == {"restored": encrypted.name, "encrypted": True}
    assert "--decrypt" in args_log.read_text()
    assert "/offline/key.txt" in args_log.read_text()
    restore_args = restore_log.read_text().splitlines()
    assert "--no-owner" in restore_args
    assert "--exit-on-error" in restore_args
    assert "--dbname=postgresql://u:p@localhost:5432/restore_db" in restore_args

    plain = tmp_path / "local.dump"
    plain.write_bytes(b"plain")
    with pytest.raises(backup.BackupError):
        backup.restore_backup(
            dump_path=plain,
            target_url="postgresql://u:p@localhost:5432/restore_db",
        )
