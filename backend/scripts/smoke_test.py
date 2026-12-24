#!/usr/bin/env python3
"""部署验收冒烟测试。

覆盖：健康检查 → 登录 → 受保护接口 → 未授权拒绝 → 登出后令牌吊销。
CI 与 NAS 部署后都可使用，全部步骤通过时退出码为 0。

用法：
    python scripts/smoke_test.py --base-url http://127.0.0.1:8000 \
        --username admin --password '初始密码'

注意：经 Nginx 访问时 /health 未必被反代，可用 --skip-health 跳过前两步。
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "/api/v1"
TIMEOUT = 20


class SmokeError(Exception):
    """A step did not behave as the deployment contract requires."""


def call(
    method: str,
    url: str,
    *,
    token: str | None = None,
    form: dict | None = None,
    json_body: dict | None = None,
):
    data = None
    headers = {"Accept": "application/json"}
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
            raw = response.read()
            content_type = response.headers.get("content-type", "")
            body = json.loads(raw) if raw and content_type.startswith("application/json") else raw
            return response.status, body
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            body = json.loads(raw)
        except Exception:
            body = raw.decode("utf-8", errors="replace")
        return exc.code, body
    except urllib.error.URLError as exc:
        raise SmokeError(f"无法连接 {url}：{exc.reason}") from exc


class Runner:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.passed = 0

    def step(self, label: str, method: str, path: str, expected: int, **kwargs):
        status, body = call(method, f"{self.base_url}{path}", **kwargs)
        if status != expected:
            raise SmokeError(f"{label}（{method} {path}）期望 {expected}，实际 {status}：{body}")
        self.passed += 1
        print(f"  ✓ {label}（{status}）")
        return body


def main() -> int:
    parser = argparse.ArgumentParser(description="IT 资产管理系统部署冒烟测试")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--skip-health", action="store_true", help="经 Nginx 访问时跳过 /health")
    args = parser.parse_args()

    runner = Runner(args.base_url)
    print(f"目标：{runner.base_url}")

    try:
        if not args.skip_health:
            body = runner.step("存活探针", "GET", "/health", 200)
            print(f"    版本：{body.get('version')}")
            body = runner.step("就绪探针（数据库 + Redis）", "GET", "/health/ready", 200)
            checks = body.get("checks", {})
            if not checks.get("database"):
                raise SmokeError(f"数据库未就绪：{body}")
            if not checks.get("redis"):
                raise SmokeError(f"Redis 未就绪（限流与令牌吊销依赖它）：{body}")

        runner.step("公开设置接口无需认证", "GET", f"{API}/settings/public", 200)
        runner.step("未认证访问受保护接口被拒绝", "GET", f"{API}/assets", 401)

        body = runner.step(
            "管理员登录", "POST", f"{API}/auth/login", 200,
            form={"username": args.username, "password": args.password},
        )
        token = body.get("access_token")
        if not token:
            raise SmokeError(f"登录响应缺少 access_token：{body}")
        if body.get("password_change_required"):
            print("    提示：初始密码尚未修改，请登录后立即修改")

        me = runner.step("获取当前用户", "GET", f"{API}/auth/me", 200, token=token)
        if me.get("username") != args.username:
            raise SmokeError(f"/auth/me 返回的用户名不符：{me}")
        permissions = me.get("permissions") or []
        print(f"    权限数：{len(permissions)}")

        runner.step("资产列表（管理员）", "GET", f"{API}/assets?page=1&page_size=5", 200, token=token)
        runner.step("角色列表", "GET", f"{API}/roles", 200, token=token)
        runner.step("权限码清单", "GET", f"{API}/roles/permissions", 200, token=token)
        runner.step("审计日志列表", "GET", f"{API}/audit-logs?page=1&page_size=5", 200, token=token)
        runner.step("仪表盘", "GET", f"{API}/dashboard/stats", 200, token=token)

        runner.step("登出", "POST", f"{API}/auth/logout", 204, token=token)
        runner.step("登出后原令牌失效", "GET", f"{API}/auth/me", 401, token=token)
    except SmokeError as exc:
        print(f"\n✗ 失败：{exc}", file=sys.stderr)
        return 1

    print(f"\n全部 {runner.passed} 项检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
