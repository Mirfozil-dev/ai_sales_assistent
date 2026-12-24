#!/usr/bin/env bash
# Локальный запуск Samsa AI Sales Assistant (только для разработки).
#
# Скрипт всегда использует локальный PostgreSQL (Docker) через LOCAL_DATABASE_URL,
# даже если в .env указан Neon: переменные окружения имеют приоритет над .env.
# Секреты из .env не печатаются. Подробная инструкция — docs/LOCAL_DEV.md.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

VENV_PY="$ROOT/.venv/bin/python"
VENV_PIP="$ROOT/.venv/bin/pip"
VENV_RUFF="$ROOT/.venv/bin/ruff"
RUN_DIR="$ROOT/.run"

LOCAL_DATABASE_URL="${LOCAL_DATABASE_URL:-postgresql+asyncpg://samsa:samsa@localhost:5432/samsa}"
LOCAL_ENVIRONMENT="${LOCAL_ENVIRONMENT:-development}"

# Направляем приложение/миграции на локальную БД (переменные окружения приоритетнее .env).
# Вызывается только командами, которым нужна БД, чтобы не влиять на unit-тесты.
use_local_db_env() {
  export DATABASE_URL="$LOCAL_DATABASE_URL"
  export DATABASE_DIRECT_URL="$LOCAL_DATABASE_URL"
  export ENVIRONMENT="$LOCAL_ENVIRONMENT"
}

info() { printf '→ %s\n' "$*"; }
warn() { printf '! %s\n' "$*" >&2; }
fail() {
  printf 'Ошибка: %s\n' "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Локальный запуск Samsa AI Sales Assistant.

Использование:
  ./scripts/local.sh <команда> [флаг]

Команды:
  setup              Создать .env (из .env.example) и .venv, установить зависимости,
                     поднять PostgreSQL в Docker, применить миграции, проверить конфигурацию.
  db                 Поднять локальный PostgreSQL (docker compose up -d db) и дождаться готовности.
  migrate            Применить миграции Alembic к локальной БД (alembic upgrade head).
  polling            Запустить бота через long polling (без публичного URL и webhook).
                     Флаг: --background — запустить в фоне (лог в .run/polling.log).
  web                Запустить FastAPI/uvicorn на http://127.0.0.1:PORT (webhook-режим).
                     Нужен публичный HTTPS-URL/туннель и scripts/set_webhook.py.
                     Флаг: --background — запустить в фоне (лог в .run/web.log).
  status             Показать, запущены ли polling/web и контейнер БД.
  stop               Остановить фоновые polling/web, запущенные этим скриптом.
  test               ruff + unit-тесты. Флаг: --integration — ещё и интеграционные
                     тесты с PostgreSQL (ВНИМАНИЕ: очищают таблицы локальной БД).
  doctor             Проверить .venv, .env, токен бота, доступность БД, ревизию миграций
                     и связь с Telegram API (без вывода секретов).
  ai-check           Проверить подключение Gemini: один тестовый запрос extract и FAQ.
  help               Эта справка.

Примеры:
  cp .env.example .env && $EDITOR .env     # впишите TELEGRAM_BOT_TOKEN из BotFather
  ./scripts/local.sh setup
  ./scripts/local.sh polling               # Ctrl+C — остановить
  ./scripts/local.sh polling --background
  ./scripts/local.sh stop
  ./scripts/local.sh test --integration

Переменные окружения:
  LOCAL_DATABASE_URL   URL локальной БД (по умолчанию postgresql+asyncpg://samsa:samsa@localhost:5432/samsa)
  LOCAL_ENVIRONMENT    ENVIRONMENT для локального запуска (по умолчанию development)
EOF
}

require_venv() {
  if [ ! -x "$VENV_PY" ]; then
    fail ".venv не найдена. Сначала выполните: ./scripts/local.sh setup"
  fi
}

ensure_env_file() {
  if [ ! -f .env ]; then
    cp .env.example .env
    info "Создан .env из .env.example."
  else
    info ".env уже существует — не изменяю."
  fi
}

ensure_venv() {
  if [ ! -x "$VENV_PY" ]; then
    command -v python3 >/dev/null 2>&1 || fail "python3 не найден. Установите Python 3.12+."
    info "Создаю .venv (python3 -m venv .venv)..."
    python3 -m venv .venv
    if [ -f "$VENV_PIP" ]; then
      "$VENV_PIP" install --upgrade pip >/dev/null
    fi
  fi
  info "Устанавливаю зависимости (pip install -e '.[dev]')..."
  "$VENV_PIP" install -e ".[dev]" >/dev/null
}

check_token() {
  if ! "$VENV_PY" - <<'PY'
from app.config import get_settings, is_placeholder

settings = get_settings()
ok = not is_placeholder(settings.telegram_bot_token) and settings.telegram_bot_id is not None
raise SystemExit(0 if ok else 1)
PY
  then
    fail "TELEGRAM_BOT_TOKEN не задан или имеет неверный формат. Впишите токен из BotFather в .env (файл в .gitignore)."
  fi
}

cmd_db() {
  command -v docker >/dev/null 2>&1 || fail "docker не найден. Установите Docker Desktop или запустите свой PostgreSQL и укажите LOCAL_DATABASE_URL."
  info "Поднимаю PostgreSQL (docker compose up -d db)..."
  docker compose up -d db
  printf '→ Жду готовности PostgreSQL'
  local attempt=0
  until docker compose exec -T db pg_isready -U samsa -d samsa >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 30 ]; then
      printf '\n'
      fail "PostgreSQL не стал готов за 30 секунд. Проверьте: docker compose logs db"
    fi
    printf '.'
    sleep 1
  done
  printf ' готов\n'
}

cmd_migrate() {
  require_venv
  use_local_db_env
  info "Применяю миграции Alembic к локальной БД..."
  "$VENV_PY" -m alembic upgrade head
}

cmd_doctor() {
  require_venv
  use_local_db_env
  info "Проверяю локальную конфигурацию..."
  "$VENV_PY" - <<'PY'
import asyncio
from urllib.parse import urlsplit

from sqlalchemy import text

from app.channels.telegram.client import TelegramAPIClient
from app.config import get_settings, is_placeholder
from app.db.session import Database


def safe_db_target(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or "?"
    port = parts.port or 5432
    database = (parts.path or "/").lstrip("/") or "?"
    return f"{host}:{port}/{database}"


async def main() -> None:
    settings = get_settings()
    print(f"  ENVIRONMENT: {settings.environment}")
    print(f"  БД (target): {safe_db_target(settings.sqlalchemy_database_url)}")

    token_ok = not is_placeholder(settings.telegram_bot_token) and settings.telegram_bot_id is not None
    print(
        "  TELEGRAM_BOT_TOKEN: "
        + (f"задан (bot_id={settings.telegram_bot_id})" if token_ok else "заглушка/неверный формат")
    )
    if settings.ai_enabled:
        configured = settings.configured_ai_providers()
        names = ", ".join(configured) if configured else "нет"
        print(
            f"  AI: включён (настроенные провайдеры: {names}; "
            f"модель Gemini: {settings.gemini_model})"
        )
    else:
        print("  AI: выключен (AI_ENABLED=false)")

    database = Database.from_settings(settings)
    try:
        try:
            await database.ping()
            print("  PostgreSQL: доступен")
        except Exception as exc:
            print(f"  PostgreSQL: НЕДОСТУПЕН ({type(exc).__name__}). Запустите: ./scripts/local.sh db")
            return
        try:
            async with database.engine.connect() as connection:
                revision = (
                    await connection.execute(text("SELECT version_num FROM alembic_version"))
                ).scalar_one_or_none()
            print(f"  Миграции: {revision or 'не применены — выполните ./scripts/local.sh migrate'}")
        except Exception as exc:
            print(f"  Миграции: не применены ({type(exc).__name__}) — ./scripts/local.sh migrate")
    finally:
        await database.dispose()

    if not token_ok:
        print("  Telegram API: пропуск (нет токена)")
        return
    client = TelegramAPIClient(settings.telegram_bot_token, timeout=8.0)
    try:
        me = await client.get_me()
        print(f"  Telegram API: @{me.get('username', '?')}")
        info = await client.get_webhook_info()
        url = info.get("url") or ""
        if url:
            host = urlsplit(url).hostname or "?"
            print(f"  Webhook установлен: {host} (polling снимет его при старте)")
        else:
            print("  Webhook: не установлен (подходит для polling)")
    except Exception as exc:
        print(f"  Telegram API: недоступен ({type(exc).__name__})")
    finally:
        await client.close()


asyncio.run(main())
PY
}

is_running() {
  local pidfile="$1"
  [ -f "$pidfile" ] || return 1
  local pid
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  [ -n "$pid" ] || return 1
  kill -0 "$pid" 2>/dev/null
}

start_background() {
  local name="$1"
  shift
  local pidfile="$RUN_DIR/$name.pid"
  local logfile="$RUN_DIR/$name.log"
  mkdir -p "$RUN_DIR"
  if is_running "$pidfile"; then
    info "$name уже запущен (PID $(cat "$pidfile")). Лог: $logfile"
    return 0
  fi
  rm -f "$pidfile"
  nohup "$@" >"$logfile" 2>&1 </dev/null &
  local pid=$!
  echo "$pid" >"$pidfile"
  sleep 2
  if ! kill -0 "$pid" 2>/dev/null; then
    rm -f "$pidfile"
    warn "не удалось запустить $name. Последние строки $logfile:"
    tail -n 20 "$logfile" >&2 || true
    return 1
  fi
  if grep -q "Не удалось запустить polling\|Ошибка Telegram API" "$logfile" 2>/dev/null; then
    warn "$name завершился с ошибкой. Последние строки $logfile:"
    tail -n 20 "$logfile" >&2 || true
    rm -f "$pidfile"
    return 1
  fi
  info "$name запущен в фоне (PID $pid). Лог: $logfile"
}

cmd_polling() {
  local flag="${1:-}"
  if [ -n "$flag" ] && [ "$flag" != "--background" ]; then
    fail "неизвестный флаг для polling: $flag (доступен только --background)"
  fi
  require_venv
  check_token
  use_local_db_env
  if [ "$flag" = "--background" ]; then
    start_background polling "$VENV_PY" -u scripts/run_polling.py
  else
    info "Запускаю бота через polling. Ctrl+C — остановить."
    exec "$VENV_PY" -u scripts/run_polling.py
  fi
}

cmd_web() {
  local flag="${1:-}"
  if [ -n "$flag" ] && [ "$flag" != "--background" ]; then
    fail "неизвестный флаг для web: $flag (доступен только --background)"
  fi
  require_venv
  use_local_db_env
  local port
  port="$("$VENV_PY" -c 'from app.config import get_settings; print(get_settings().port)')"
  if [ "$flag" = "--background" ]; then
    start_background web "$VENV_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$port" --no-access-log
  else
    info "Запускаю FastAPI на http://127.0.0.1:$port (Ctrl+C — остановить)."
    info "Webhook нужно направить на публичный HTTPS-URL: scripts/set_webhook.py (см. docs/LOCAL_DEV.md)."
    exec "$VENV_PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$port" --reload --no-access-log
  fi
}

stop_one() {
  local name="$1"
  local pidfile="$RUN_DIR/$name.pid"
  if [ ! -f "$pidfile" ]; then
    info "$name: не запущен через скрипт (pidfile нет)."
    return 0
  fi
  local pid
  pid="$(cat "$pidfile" 2>/dev/null || true)"
  if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
    kill "$pid" 2>/dev/null || true
    local attempt=0
    while kill -0 "$pid" 2>/dev/null && [ "$attempt" -lt 20 ]; do
      sleep 0.25
      attempt=$((attempt + 1))
    done
    if kill -0 "$pid" 2>/dev/null; then
      kill -9 "$pid" 2>/dev/null || true
    fi
    info "$name остановлен (PID $pid)."
  else
    info "$name: процесс уже не работает."
  fi
  rm -f "$pidfile"
}

cmd_stop() {
  stop_one polling
  stop_one web
}

cmd_status() {
  local name pidfile pid
  for name in polling web; do
    pidfile="$RUN_DIR/$name.pid"
    if is_running "$pidfile"; then
      pid="$(cat "$pidfile")"
      echo "$name: запущен (PID $pid, лог: $RUN_DIR/$name.log)"
    else
      echo "$name: не запущен"
    fi
  done
  if command -v docker >/dev/null 2>&1; then
    echo "PostgreSQL (docker compose):"
    docker compose ps db 2>/dev/null || true
  fi
}

cmd_test() {
  local flag="${1:-}"
  if [ -n "$flag" ] && [ "$flag" != "--integration" ]; then
    fail "неизвестный флаг для test: $flag (доступен только --integration)"
  fi
  require_venv
  info "ruff check..."
  if [ -x "$VENV_RUFF" ]; then
    "$VENV_RUFF" check app tests scripts alembic
  else
    "$VENV_PY" -m ruff check app tests scripts alembic
  fi
  info "unit-тесты..."
  # Не пробрасываем DATABASE_URL/ENVIRONMENT в тесты конфигурации.
  env -u DATABASE_URL -u DATABASE_DIRECT_URL -u ENVIRONMENT "$VENV_PY" -m pytest
  if [ "$flag" = "--integration" ]; then
    warn "Интеграционные тесты очищают таблицы локальной БД ($LOCAL_DATABASE_URL)."
    if command -v docker >/dev/null 2>&1; then
      cmd_db
    fi
    cmd_migrate
    info "интеграционные тесты (PostgreSQL)..."
    env -u DATABASE_URL -u DATABASE_DIRECT_URL -u ENVIRONMENT \
      TEST_DATABASE_URL="$LOCAL_DATABASE_URL" "$VENV_PY" -m pytest
  fi
}

cmd_ai_check() {
  require_venv
  info "Проверяю AI-провайдеров тестовым запросом (ключи не печатаются)..."
  "$VENV_PY" scripts/check_ai.py
}

cmd_setup() {
  ensure_env_file
  ensure_venv
  cmd_db
  cmd_migrate
  echo
  cmd_doctor
  echo
  if ! "$VENV_PY" - <<'PY'
from app.config import get_settings, is_placeholder

settings = get_settings()
raise SystemExit(0 if not is_placeholder(settings.telegram_bot_token) else 1)
PY
  then
    warn "TELEGRAM_BOT_TOKEN пока заглушка: впишите токен из BotFather в .env, затем: ./scripts/local.sh doctor"
  fi
  echo "Готово. Запуск бота:"
  echo "  ./scripts/local.sh polling                # в терминале, Ctrl+C — остановить"
  echo "  ./scripts/local.sh polling --background   # в фоне, лог в .run/polling.log"
}

case "${1:-help}" in
  setup)
    cmd_setup
    ;;
  db)
    cmd_db
    ;;
  migrate)
    cmd_migrate
    ;;
  polling | poll)
    shift
    cmd_polling "${1:-}"
    ;;
  web)
    shift
    cmd_web "${1:-}"
    ;;
  doctor)
    cmd_doctor
    ;;
  ai-check)
    cmd_ai_check
    ;;
  test)
    shift
    cmd_test "${1:-}"
    ;;
  status)
    cmd_status
    ;;
  stop)
    cmd_stop
    ;;
  help | -h | --help)
    usage
    ;;
  *)
    warn "неизвестная команда: ${1}"
    echo
    usage
    exit 2
    ;;
esac
