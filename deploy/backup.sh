#!/bin/sh
# 数据库与上传文件备份。在仓库根目录执行：
#   sh deploy/backup.sh
# 建议加入 NAS 计划任务（每天凌晨 3 点）：
#   0 3 * * * cd /vol1/docker/it-asset-management && sh deploy/backup.sh >> backup/backup.log 2>&1
set -eu

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

BACKUP_DIR="${BACKUP_DIR:-$ROOT_DIR/backup}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
PROJECT="${COMPOSE_PROJECT_NAME:-itasset}"

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  . ./.env
  set +a
fi

POSTGRES_USER="${POSTGRES_USER:-postgres}"
POSTGRES_DB="${POSTGRES_DB:-itasset}"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
TS="$(date +%Y%m%d-%H%M%S)"

log() { printf '[backup] %s %s\n' "$(date '+%F %T')" "$*"; }

# ---------- 1. 数据库 ----------
DB_FILE="$BACKUP_DIR/db-$TS.sql.gz"
log "导出数据库 $POSTGRES_DB -> $DB_FILE"
docker compose exec -T postgres \
  pg_dump --clean --if-exists --no-owner --no-privileges \
  -U "$POSTGRES_USER" "$POSTGRES_DB" | gzip -9 > "$DB_FILE"

gzip -t "$DB_FILE" || { log "备份文件损坏：$DB_FILE"; exit 1; }
if [ ! -s "$DB_FILE" ]; then
  log "备份文件为空：$DB_FILE"
  exit 1
fi

# ---------- 2. 上传文件（Logo / Favicon 等） ----------
STATIC_FILE="$BACKUP_DIR/static-$TS.tar.gz"
log "打包上传文件卷 ${PROJECT}_static -> $STATIC_FILE"
docker run --rm \
  -v "${PROJECT}_static:/data:ro" \
  -v "$BACKUP_DIR:/backup" \
  alpine:3.20 tar czf "/backup/static-$TS.tar.gz" -C /data .

# ---------- 2b. 私有附件（发票 / 合同 / 照片） ----------
ATTACH_FILE="$BACKUP_DIR/attachments-$TS.tar.gz"
log "打包附件卷 ${PROJECT}_attachments -> $ATTACH_FILE"
docker run --rm \
  -v "${PROJECT}_attachments:/data:ro" \
  -v "$BACKUP_DIR:/backup" \
  alpine:3.20 tar czf "/backup/attachments-$TS.tar.gz" -C /data .

# ---------- 3. 部署配置（含密钥，权限 600） ----------
if [ "${BACKUP_ENV:-true}" = "true" ] && [ -f .env ]; then
  cp .env "$BACKUP_DIR/env-$TS"
  chmod 600 "$BACKUP_DIR/env-$TS"
  log "已备份 .env（注意：其中含密钥，请妥善保管）"
fi

# ---------- 4. 清理过期备份 ----------
log "清理 $RETENTION_DAYS 天前的备份"
find "$BACKUP_DIR" -maxdepth 1 -type f \( -name 'db-*.sql.gz' -o -name 'static-*.tar.gz' -o -name 'attachments-*.tar.gz' -o -name 'env-*' \) \
  -mtime "+$RETENTION_DAYS" -print -delete

log "完成：$(ls -1 "$BACKUP_DIR" | wc -l) 个文件，目录 $BACKUP_DIR"
