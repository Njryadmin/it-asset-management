#!/bin/sh
# 从备份恢复。会覆盖当前数据库内容，请在维护窗口内执行。
#   sh deploy/restore.sh backup/db-20260101-030000.sql.gz [backup/static-20260101-030000.tar.gz]
set -eu

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

DB_FILE="${1:-}"
STATIC_FILE="${2:-}"
ATTACH_FILE="${3:-}"
PROJECT="${COMPOSE_PROJECT_NAME:-itasset}"

if [ -z "$DB_FILE" ] || [ ! -f "$DB_FILE" ]; then
  echo "用法：sh deploy/restore.sh <db-*.sql.gz> [static-*.tar.gz] [attachments-*.tar.gz]" >&2
  exit 1
fi

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi
POSTGRES_USER="${POSTGRES_USER:-postgres}"
POSTGRES_DB="${POSTGRES_DB:-itasset}"

log() { printf '[restore] %s %s\n' "$(date '+%F %T')" "$*"; }

log "停止后端与前端（数据库保持运行）"
docker compose stop backend frontend

log "恢复数据库 $POSTGRES_DB <- $DB_FILE"
gunzip -c "$DB_FILE" | docker compose exec -T postgres \
  psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" "$POSTGRES_DB"

if [ -n "$STATIC_FILE" ] && [ -f "$STATIC_FILE" ]; then
  log "恢复上传文件卷 ${PROJECT}_static <- $STATIC_FILE"
  docker run --rm \
    -v "${PROJECT}_static:/data" \
    -v "$(cd "$(dirname "$STATIC_FILE")" && pwd):/backup:ro" \
    alpine:3.20 sh -c "rm -rf /data/* && tar xzf '/backup/$(basename "$STATIC_FILE")' -C /data"
fi

if [ -n "$ATTACH_FILE" ] && [ -f "$ATTACH_FILE" ]; then
  log "恢复附件卷 ${PROJECT}_attachments <- $ATTACH_FILE"
  docker run --rm \
    -v "${PROJECT}_attachments:/data" \
    -v "$(cd "$(dirname "$ATTACH_FILE")" && pwd):/backup:ro" \
    alpine:3.20 sh -c "rm -rf /data/* && tar xzf '/backup/$(basename "$ATTACH_FILE")' -C /data"
fi

log "启动服务"
docker compose up -d

log "完成。建议执行冒烟测试："
log "  docker compose exec backend python scripts/smoke_test.py --base-url http://127.0.0.1:8000 --username <管理员> --password '<密码>'"
