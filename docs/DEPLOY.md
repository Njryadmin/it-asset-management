# 部署与运维手册

本文档面向在 NAS / Linux 服务器上用 Docker Compose 部署 IT 资产管理系统的场景。

## 1. 架构概览

```
局域网浏览器
    │  http://<NAS-IP>:13080
    ▼
┌──────────── frontend (nginx) ────────────┐   edge 网络（唯一发布端口）
│  静态资源 + /api、/static、/health 反代    │
└───────────────┬──────────────────────────┘
                │ internal 网络（无网关、不可出网、宿主机不可直连）
┌───────────────▼──────────────────────────┐
│ backend (FastAPI, 非 root 运行)           │
│   ├─ postgres:15-alpine   → itasset_pgdata   │
│   ├─ redis:7-alpine (AOF) → itasset_redisdata│
│   └─ static 上传目录       → itasset_static   │
└──────────────────────────────────────────┘
```

要点：

- 只有前端容器发布端口；PostgreSQL、Redis、后端 API 都不暴露到宿主机，宿主机上已有服务不会被抢占端口，也不会被外部直接访问数据库。
- 数据库、缓存、API 位于 `internal` 网络，该网络没有网关，容器无法主动访问外网。
- 后端启动时自动执行 `alembic upgrade head`，应用本身不再在运行时建表。

## 2. 部署前检查

在 NAS 上确认目标端口空闲（默认 13080）：

```sh
ss -lntp | grep -E ':(13080|5432|6379|8000)\b' || echo "目标端口空闲"
docker ps --format 'table {{.Names}}\t{{.Ports}}'
```

若 13080 已被占用，修改 `.env` 中的 `FRONTEND_PORT` 即可，其余端口都在容器网络内部，不受影响。

## 3. 首次部署

```sh
# 1) 取代码
sudo mkdir -p /vol1/docker && cd /vol1/docker
git clone https://github.com/Njryadmin/it-asset-management.git
cd it-asset-management

# 2) 生成配置
cp .env.example .env
chmod 600 .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # 生成 SECRET_KEY
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # 生成 POSTGRES_PASSWORD
# 编辑 .env 填入 SECRET_KEY / POSTGRES_PASSWORD；
# 仅局域网暴露时把 BIND_ADDRESS 改成 NAS 局域网 IP

# 3) 校验配置并启动
docker compose config > /dev/null && echo "配置校验通过"
docker compose up -d --build

# 4) 查看状态
docker compose ps
docker compose logs -f backend
```

### 获取初始管理员密码

`ADMIN_INIT_PASSWORD` 留空时，后端首次启动会生成随机密码并**只在日志中打印一次**：

```sh
docker compose logs backend | grep -o '初始密码[^"]*'
```

拿到密码后立即登录并修改（系统会强制要求）。若日志已被轮转清理，可清空数据库卷重新初始化，或由管理员在「用户管理」中重置密码。

### 部署验收

```sh
# 1) 只读冒烟：健康检查、登录、RBAC、登出后令牌吊销
docker compose exec backend python scripts/smoke_test.py \
  --base-url http://127.0.0.1:8000 --username admin --password '<密码>'

# 2) 业务流验收（会写入数据，建议在全新部署上执行一次，结束后加 --cleanup 清理）
docker compose exec backend python scripts/flow_test.py \
  --base-url http://127.0.0.1:8000 --username admin --password '<密码>' --cleanup
```

`flow_test.py` 覆盖：基础数据 → 资产 → 采购申请 → 提交 → 审批（含禁止自审）→ 入库自动生成资产编号（校验编号格式与长度稳定）→ 审计留痕 → 部门数据范围隔离 → 维保记录 → 报表/提醒/折旧 → 资产转移 → 登录失败锁定。全部通过即表示核心业务链路可用。

## 4. 日常运维

| 操作 | 命令 |
| --- | --- |
| 查看状态 | `docker compose ps` |
| 查看日志 | `docker compose logs -f backend` |
| 重启后端 | `docker compose restart backend` |
| 停止服务 | `docker compose down`（数据卷保留） |
| 进入后端容器 | `docker compose exec backend sh` |
| 手工执行迁移 | `docker compose exec backend alembic upgrade head` |

### 升级到新版本

```sh
cd /vol1/docker/it-asset-management
sh deploy/backup.sh            # 先备份
git pull
docker compose up -d --build   # 启动时自动执行迁移
docker compose logs -f backend
```

### 备份与恢复

```sh
sh deploy/backup.sh                       # 备份数据库 + 上传文件 + .env，默认保留 14 天
sh deploy/restore.sh backup/db-YYYYmmdd-HHMMSS.sql.gz backup/static-YYYYmmdd-HHMMSS.tar.gz
```

建议在 NAS 计划任务中每天执行：

```
0 3 * * * cd /vol1/docker/it-asset-management && sh deploy/backup.sh >> backup/backup.log 2>&1
```

备份目录 `backup/` 含数据库全量数据与 `.env`（内含密钥），请确保只有管理员可读，并定期同步到 NAS 之外的位置。

## 5. 从 v2.0.1 升级（保留旧数据）

旧版本由应用启动时自动建表，没有迁移记录。升级步骤：

```sh
docker compose down
# 用旧版镜像启动一次，确认数据库可连，然后标记基线
docker compose run --rm backend alembic stamp 0001_baseline
docker compose up -d --build      # 自动执行 0002 迁移：RBAC 表、令牌字段、金额精度、索引
```

`0002` 迁移会新增角色表、用户令牌字段、金额 `Numeric(14,2)`、保修期改日期类型与若干索引。执行前务必备份。若选择全新初始化（清空旧数据），直接按第 3 节部署即可，不需要 `stamp`。

## 6. HTTPS（可选）

1. 把证书放入 `deploy/ssl/`（如 `cert.pem`、`key.pem`）。
2. 在 `.env` 中设置：

```env
SSL_CERT_PATH=/etc/nginx/ssl/cert.pem
SSL_KEY_PATH=/etc/nginx/ssl/key.pem
FRONTEND_PORT=13080
```

3. `docker compose up -d frontend` 重新生成 Nginx 配置。启用后 HTTP 会自动跳转到 HTTPS，端口仍只需发布一个（容器内 80 跳转 443 需要同时映射，见 `frontend/docker/nginx.conf`）。

仅局域网使用且无证书时，保持 `SSL_CERT_PATH` 为空即可。

## 7. 安全清单

- [ ] `SECRET_KEY`、`POSTGRES_PASSWORD` 使用随机值，且 `.env` 权限为 600
- [ ] 初始管理员密码已修改；`ALLOW_PUBLIC_REGISTRATION=false`
- [ ] `BIND_ADDRESS` 指向局域网 IP，避免暴露到公网
- [ ] 数据库与 Redis 未发布到宿主机（`docker compose ps` 中只有前端有端口映射）
- [ ] 备份已配置并验证可恢复
- [ ] NAS 管理员账号使用强密码并定期轮换

## 8. 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| 后端启动即退出，日志提示 `SECRET_KEY 未配置或长度不足` | `.env` 未填写或不足 32 位，补齐后重启 |
| 后端日志 `数据库不可达` | PostgreSQL 健康检查未通过，查看 `docker compose logs postgres` |
| 登录提示「账号已锁定」 | 连续失败 5 次触发 15 分钟锁定，等待或由管理员解锁 |
| 前端 502 | 后端尚未就绪，查看 `docker compose logs backend`；健康检查通过后自动恢复 |
| 上传 Logo 报 413 | Nginx 默认请求体上限 1 MB，已在配置中放宽到 8 MB；后端另有 5 MB 白名单校验 |
| 迁移报 `relation already exists` | 旧库未标记基线，见第 5 节 |
| 容器日志 `cannot open /app/docker-entrypoint.sh: Permission denied` | 宿主机仓库文件权限位为 000（fnOS 的 btrfs 卷常见）。镜像构建时已自动归一化权限；若仍出现，执行 `chmod -R u+rwX .` 后重新 `docker compose up -d --build` |
| `sh deploy/backup.sh` 报 Permission denied | 同上，先 `chmod -R u+rwX .`（脚本已按可执行模式入库） |
