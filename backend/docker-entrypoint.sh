#!/bin/sh
# Container entrypoint: wait for PostgreSQL, apply migrations, then exec the CMD.
set -eu

log() { printf '[entrypoint] %s\n' "$*"; }

# --- 1. Wait for the database (compose healthchecks already gate startup, this
#        only covers restarts where the database is still recovering). ---
if [ "${WAIT_FOR_DB:-true}" = "true" ]; then
  log "等待数据库 ${POSTGRES_SERVER:-postgres}:${POSTGRES_PORT:-5432} ..."
  python - <<'PY'
import os, socket, sys, time

host = os.environ.get("POSTGRES_SERVER", "postgres")
port = int(os.environ.get("POSTGRES_PORT", "5432"))
deadline = time.monotonic() + float(os.environ.get("DB_WAIT_SECONDS", "60"))

while True:
    try:
        with socket.create_connection((host, port), timeout=3):
            break
    except OSError as exc:
        if time.monotonic() > deadline:
            print(f"[entrypoint] 数据库不可达：{exc}", file=sys.stderr)
            sys.exit(1)
        time.sleep(2)
PY
fi

# --- 2. Schema migrations. Alembic is the only component allowed to change the
#        schema; the application never issues DDL at runtime. ---
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  log "执行数据库迁移 alembic upgrade head"
  alembic upgrade head
fi

log "启动应用：$*"
exec "$@"
