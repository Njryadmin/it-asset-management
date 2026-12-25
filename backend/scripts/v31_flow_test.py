#!/usr/bin/env python3
"""v3.1 端到端验收：生命周期 / 通知 / 检索 / 智能助手（需要可写的真实数据库）。

覆盖：状态机 → 附件 → 领用·归还·逾期 → 维保状态回写 → 盘点 → 报废处置
→ 折旧快照 → 采购按数量入库 → 邮件通知 → 提醒中心 → 全局搜索 → AI 助手。

用法：
    python scripts/v31_flow_test.py --base-url http://127.0.0.1:8000 \
        --username admin --password '<密码>'
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from smoke_test import SmokeError, call

API = "/api/v1"
TEST_PASSWORD = "V31-Test-Passw0rd!"
PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def ensure(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeError(message)


class V31:
    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")
        self.passed = 0

    def step(
        self,
        label: str,
        method: str,
        path: str,
        expected: int | set[int],
        *,
        token: str | None = None,
        json_body: dict | None = None,
        form: dict | None = None,
        quiet: bool = False,
    ):
        allowed = {expected} if isinstance(expected, int) else expected
        status, body = call(
            method, f"{self.base}{path}", token=token, form=form, json_body=json_body
        )
        if status not in allowed:
            raise SmokeError(
                f"{label}（{method} {path}）期望 {sorted(allowed)}，实际 {status}：{body}"
            )
        self.passed += 1
        if not quiet:
            print(f"  ✓ {label}（{status}）")
        return body

    def raw(
        self,
        label: str,
        method: str,
        path: str,
        expected: int | set[int],
        *,
        token: str | None = None,
        data: bytes | None = None,
        content_type: str | None = None,
    ) -> tuple[int, bytes, dict]:
        allowed = {expected} if isinstance(expected, int) else expected
        headers = {"Accept": "*/*"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if content_type:
            headers["Content-Type"] = content_type
        request = urllib.request.Request(
            f"{self.base}{path}", data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                status, raw, resp_headers = (
                    response.status,
                    response.read(),
                    {k.lower(): v for k, v in response.headers.items()},
                )
        except urllib.error.HTTPError as exc:
            status, raw, resp_headers = (
                exc.code,
                exc.read(),
                {k.lower(): v for k, v in exc.headers.items()},
            )
        if status not in allowed:
            raise SmokeError(
                f"{label}（{method} {path}）期望 {sorted(allowed)}，实际 {status}：{raw[:400]!r}"
            )
        self.passed += 1
        print(f"  ✓ {label}（{status}）")
        return status, raw, resp_headers

    def upload(
        self,
        label: str,
        path: str,
        token: str,
        filename: str,
        content: bytes,
        content_type: str,
        fields: dict | None = None,
        expected: int | set[int] = 200,
    ) -> dict | None:
        boundary = "----v31boundary9f2c"
        parts: list[bytes] = []
        for key, value in (fields or {}).items():
            parts.append(
                (
                    f"--{boundary}\r\n"
                    f'Content-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
                ).encode()
            )
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n\r\n"
            ).encode()
            + content
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)

        status, raw, _ = self.raw(
            label,
            "POST",
            path,
            expected,
            token=token,
            data=body,
            content_type=f"multipart/form-data; boundary={boundary}",
        )
        try:
            return json.loads(raw)
        except Exception:
            return None

    def login(self, username: str, password: str) -> str:
        body = self.step(
            f"登录 {username}",
            "POST",
            f"{API}/auth/login",
            200,
            form={"username": username, "password": password},
            quiet=True,
        )
        token = body.get("access_token")
        ensure(bool(token), f"{username} 登录响应缺少 access_token：{body}")
        return token


def main() -> int:
    parser = argparse.ArgumentParser(description="IT 资产管理系统 v3.1 验收测试")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", required=True)
    args = parser.parse_args()

    t = V31(args.base_url)
    ts = int(time.time())
    print(f"目标：{t.base}（批次 {ts}）")

    try:
        admin = t.login(args.username, args.password)
        print("  ✓ 管理员登录")

        # ------------------------------------------------------------ 状态机
        transitions = t.step("状态流转目录", "GET", f"{API}/asset-status/transitions", 200, token=admin)
        ensure(isinstance(transitions.get("transitions"), list), "transitions 必须是数组")
        ensure(isinstance(transitions.get("labels"), list), "labels 必须是数组")
        by_from = {item["from"]: item["to"] for item in transitions["transitions"]}
        ensure(by_from.get("scrapped") == [], f"scrapped 必须是终态：{by_from}")
        ensure("in_use" in by_from.get("idle", []), f"idle 应可流转到 in_use：{by_from}")
        ensure(
            all(isinstance(item.get("value"), str) for item in transitions["labels"]),
            "labels 的状态码必须放在 value 值里",
        )

        category = t.step(
            "创建分类",
            "POST",
            f"{API}/categories",
            {200, 201},
            token=admin,
            json_body={"name": f"V31-分类-{ts}", "code": f"V31CAT{ts}"},
        )
        department = t.step(
            "创建部门",
            "POST",
            f"{API}/departments",
            {200, 201},
            token=admin,
            json_body={"name": f"V31-部门-{ts}", "code": f"V31DEPT{ts}"},
        )

        def new_asset(suffix: str, **extra) -> dict:
            payload = {
                "name": f"V31-资产{suffix}-{ts}",
                "asset_code": f"V31-{ts}-{suffix}",
                "category_id": category["id"],
                "department_id": department["id"],
                "status": "idle",
                "purchase_date": "2026-01-15",
                "purchase_price": "5000.00",
                "depreciation_years": 5,
                "depreciation_method": "straight-line",
                "salvage_rate": "5.00",
            }
            payload.update(extra)
            return t.step(
                f"创建资产 {suffix}", "POST", f"{API}/assets", 201, token=admin, json_body=payload
            )

        asset = new_asset("A")

        t.step(
            "合法状态流转 idle→in_use",
            "PUT",
            f"{API}/assets/{asset['id']}",
            200,
            token=admin,
            json_body={"status": "in_use"},
        )
        t.step(
            "直接改成 scrapped 被拒绝",
            "PUT",
            f"{API}/assets/{asset['id']}",
            400,
            token=admin,
            json_body={"status": "scrapped"},
        )
        t.step(
            "非法流转 in_use→scrapped 之外也被状态机约束（maintenance 合法）",
            "PUT",
            f"{API}/assets/{asset['id']}",
            200,
            token=admin,
            json_body={"status": "maintenance"},
        )
        t.step(
            "流转回 idle",
            "PUT",
            f"{API}/assets/{asset['id']}",
            200,
            token=admin,
            json_body={"status": "idle"},
        )

        listing = t.step("资产列表", "GET", f"{API}/assets?page=1&page_size=5", 200, token=admin)
        ensure(listing["items"], "资产列表为空")
        first = listing["items"][0]
        # 资产沿用既有 snake_case 契约（前端拦截器负责转 camelCase）
        for key in ("assigned_user_name", "department_name", "category_name", "supplier_name"):
            ensure(key in first, f"资产列表缺少显示名字段 {key}：{sorted(first)}")
        ensure(first.get("category_name"), f"category_name 未解析：{first}")

        # ------------------------------------------------------------ 附件
        uploaded = t.upload(
            "上传附件（PNG）",
            f"{API}/assets/{asset['id']}/attachments",
            admin,
            "发票扫描件.png",
            PNG_BYTES,
            "image/png",
            fields={"kind": "invoice"},
            expected={200, 201},
        )
        ensure(uploaded and uploaded.get("id"), f"上传响应缺少 id：{uploaded}")
        ensure(uploaded.get("originalName") == "发票扫描件.png", f"原始文件名丢失：{uploaded}")

        attachments = t.step(
            "附件列表", "GET", f"{API}/assets/{asset['id']}/attachments", 200, token=admin
        )
        ensure(attachments["total"] == 1, f"附件数量异常：{attachments}")

        _, raw, headers = t.raw(
            "下载附件",
            "GET",
            f"{API}/attachments/{uploaded['id']}/download",
            200,
            token=admin,
        )
        ensure(raw.startswith(b"\x89PNG"), "下载内容不是原始 PNG")
        disposition = headers.get("content-disposition") or ""
        ensure(
            "attachment" in disposition.lower(),
            f"下载未以附件方式下发：{disposition}",
        )

        t.upload(
            "危险扩展名被拒绝",
            f"{API}/assets/{asset['id']}/attachments",
            admin,
            "payload.exe",
            b"MZ\x90\x00",
            "application/octet-stream",
            expected=400,
        )
        t.upload(
            "扩展名与内容不符被拒绝",
            f"{API}/assets/{asset['id']}/attachments",
            admin,
            "fake.png",
            b"not-a-png-at-all",
            "image/png",
            expected=400,
        )

        t.step("删除附件", "DELETE", f"{API}/attachments/{uploaded['id']}", 200, token=admin)
        after_delete = t.step(
            "删除后列表为空", "GET", f"{API}/assets/{asset['id']}/attachments", 200, token=admin
        )
        ensure(after_delete["total"] == 0, f"附件未删除：{after_delete}")

        # ------------------------------------------------- 领用 / 归还 / 逾期
        holder = t.step(
            "创建领用人",
            "POST",
            f"{API}/users",
            201,
            token=admin,
            json_body={
                "username": f"v31_holder_{ts}",
                "email": f"v31_holder_{ts}@example.com",
                "password": TEST_PASSWORD,
                "full_name": "V31 领用人",
            },
        )
        # 后端按 UTC 当天判断逾期，这里同样用 UTC 日期避免时区导致的边界误判
        yesterday = (
            datetime.now(timezone.utc).date() - timedelta(days=1)
        ).isoformat()
        t.step(
            "领用（带预计归还日，已过期）",
            "POST",
            f"{API}/asset-transfers",
            {200, 201},
            token=admin,
            json_body={
                "asset_id": asset["id"],
                "to_user_id": holder["id"],
                "transfer_type": "assign",
                "expected_return_date": yesterday,
                "reason": "V31 验收",
            },
        )
        after_assign = t.step("资产详情", "GET", f"{API}/assets/{asset['id']}", 200, token=admin)
        ensure(after_assign["status"] == "in_use", f"领用后状态应为 in_use：{after_assign['status']}")
        ensure(after_assign.get("assigned_user_name"), "详情缺少 assigned_user_name")

        mine = t.step(
            "按使用人过滤资产",
            "GET",
            f"{API}/assets?assigned_to={holder['id']}&page=1&page_size=20",
            200,
            token=admin,
        )
        ensure(
            any(item["id"] == asset["id"] for item in mine["items"]),
            f"按使用人过滤未返回该资产：{mine}",
        )
        ensure(
            all(item["assigned_to"] == holder["id"] for item in mine["items"]),
            f"按使用人过滤返回了其他使用人的资产：{mine['items']}",
        )

        overdue = t.step("逾期列表", "GET", f"{API}/asset-transfers/overdue", 200, token=admin)
        ensure(
            any(item["assetId"] == asset["id"] for item in overdue["items"]),
            f"逾期列表未包含该资产：{overdue}",
        )

        t.step(
            "归还",
            "POST",
            f"{API}/asset-transfers",
            {200, 201},
            token=admin,
            json_body={
                "asset_id": asset["id"],
                "transfer_type": "revoke",
                "reason": "V31 验收归还",
            },
        )
        after_revoke = t.step("归还后资产详情", "GET", f"{API}/assets/{asset['id']}", 200, token=admin)
        ensure(after_revoke["status"] == "idle", f"归还后状态应为 idle：{after_revoke['status']}")
        overdue_after = t.step(
            "归还后逾期列表", "GET", f"{API}/asset-transfers/overdue", 200, token=admin
        )
        ensure(
            not any(item["assetId"] == asset["id"] for item in overdue_after["items"]),
            "归还后仍在逾期列表中",
        )

        # ------------------------------------------------------------ 维保
        log = t.step(
            "新增维保记录",
            "POST",
            f"{API}/asset-maintenance-logs",
            {200, 201},
            token=admin,
            json_body={
                "asset_id": asset["id"],
                "maintenance_type": "repair",
                "maintenance_date": date.today().isoformat(),
                "description": "V31 验收维保",
            },
        )
        in_maintenance = t.step("维保中资产详情", "GET", f"{API}/assets/{asset['id']}", 200, token=admin)
        ensure(
            in_maintenance["status"] == "maintenance",
            f"新增维保后状态应为 maintenance：{in_maintenance['status']}",
        )
        t.step("删除维保记录", "DELETE", f"{API}/asset-maintenance-logs/{log['id']}", 200, token=admin)
        after_log = t.step("删除维保后资产详情", "GET", f"{API}/assets/{asset['id']}", 200, token=admin)
        ensure(after_log["status"] != "maintenance", "删除维保后状态未回写")

        # ------------------------------------------------------------ 盘点
        stocktake = t.step(
            "发起盘点（全部资产）",
            "POST",
            f"{API}/stocktakes",
            {200, 201},
            token=admin,
            json_body={"name": f"V31-盘点-{ts}", "scopeType": "all", "note": "V31 验收"},
        )
        ensure(stocktake["status"] == "draft", f"新盘点单应为 draft：{stocktake['status']}")
        t.step(
            "开始盘点", "POST", f"{API}/stocktakes/{stocktake['id']}/start", 200, token=admin
        )
        items = t.step(
            "盘点明细", "GET", f"{API}/stocktakes/{stocktake['id']}/items?page=1&page_size=50", 200, token=admin
        )
        ensure(items["total"] > 0, f"盘点明细为空：{items}")
        line = items["items"][0]
        t.step(
            "登记盘点结果（账实相符）",
            "PUT",
            f"{API}/stocktakes/{stocktake['id']}/items/{line['id']}",
            200,
            token=admin,
            json_body={"result": "match", "note": "V31 验收"},
        )
        completed = t.step(
            "完成盘点", "POST", f"{API}/stocktakes/{stocktake['id']}/complete", 200, token=admin
        )
        ensure(completed["status"] == "completed", f"盘点未完成：{completed['status']}")
        ensure(completed.get("stats"), f"完成盘点后缺少统计：{completed}")
        ensure(
            completed.get("scopeName") is None,
            f"全部资产范围的 scopeName 应为 null：{completed.get('scopeName')}",
        )

        # 按部门盘点：范围名称由后端解析，前端无需额外读取权限
        dept_stocktake = t.step(
            "发起盘点（按部门）",
            "POST",
            f"{API}/stocktakes",
            {200, 201},
            token=admin,
            json_body={
                "name": f"V31-部门盘点-{ts}",
                "scopeType": "department",
                "scopeId": department["id"],
            },
        )
        ensure(
            dept_stocktake.get("scopeName") == department["name"],
            f"部门盘点缺少 scopeName：{dept_stocktake.get('scopeName')}",
        )
        dept_list = t.step(
            "部门盘点出现在列表", "GET", f"{API}/stocktakes?page=1&page_size=50", 200, token=admin
        )
        listed = next(
            (row for row in dept_list["items"] if row["id"] == dept_stocktake["id"]), None
        )
        ensure(listed is not None, "列表中找不到部门盘点单")
        ensure(
            listed.get("scopeName") == department["name"],
            f"列表中的部门盘点缺少 scopeName：{listed.get('scopeName')}",
        )
        t.step(
            "开始部门盘点",
            "POST",
            f"{API}/stocktakes/{dept_stocktake['id']}/start",
            200,
            token=admin,
        )
        dept_items = t.step(
            "部门盘点明细",
            "GET",
            f"{API}/stocktakes/{dept_stocktake['id']}/items?page=1&page_size=50",
            200,
            token=admin,
        )
        ensure(dept_items["total"] > 0, f"部门盘点明细为空：{dept_items}")
        dept_line = dept_items["items"][0]
        filled = t.step(
            "登记实盘信息",
            "PUT",
            f"{API}/stocktakes/{dept_stocktake['id']}/items/{dept_line['id']}",
            200,
            token=admin,
            json_body={
                "result": "moved",
                "actualDepartmentId": department["id"],
                "actualUserId": holder["id"],
                "note": "V31 实盘备注",
            },
        )
        ensure(filled.get("note") == "V31 实盘备注", f"备注未写入：{filled.get('note')}")
        ensure(
            filled.get("actualUserId") == holder["id"],
            f"实盘使用人未写入：{filled.get('actualUserId')}",
        )
        cleared = t.step(
            "显式传 null 清空实盘字段",
            "PUT",
            f"{API}/stocktakes/{dept_stocktake['id']}/items/{dept_line['id']}",
            200,
            token=admin,
            json_body={
                "result": "match",
                "actualDepartmentId": None,
                "note": None,
            },
        )
        ensure(cleared.get("note") is None, f"备注未被清空：{cleared.get('note')}")
        ensure(
            cleared.get("actualDepartmentId") is None,
            f"实盘部门未被清空：{cleared.get('actualDepartmentId')}",
        )
        ensure(
            cleared.get("actualUserId") == holder["id"],
            f"未在请求中出现的字段不应被改动：{cleared.get('actualUserId')}",
        )
        t.step(
            "取消部门盘点",
            "POST",
            f"{API}/stocktakes/{dept_stocktake['id']}/cancel",
            200,
            token=admin,
        )

        # ------------------------------------------------------------ 报废处置
        approver = t.step(
            "创建审批人",
            "POST",
            f"{API}/users",
            201,
            token=admin,
            json_body={
                "username": f"v31_appr_{ts}",
                "email": f"v31_appr_{ts}@example.com",
                "password": TEST_PASSWORD,
                "full_name": "V31 审批人",
            },
        )
        t.step(
            "为审批人分配 admin 角色",
            "PUT",
            f"{API}/users/{approver['id']}/roles",
            200,
            token=admin,
            json_body={"assignments": [{"role_code": "admin", "scope_type": "global"}]},
        )
        approver_token = t.login(approver["username"], TEST_PASSWORD)

        scrap_asset = new_asset("S")
        disposal = t.step(
            "发起报废申请",
            "POST",
            f"{API}/disposals",
            {200, 201},
            token=admin,
            json_body={"assetId": scrap_asset["id"], "reason": "V31 验收：设备老化"},
        )
        ensure(disposal["status"] == "pending", f"新处置单应为 pending：{disposal['status']}")

        center_pending = t.step(
            "提醒中心含待处置单", "GET", f"{API}/reminders/center", 200, token=admin
        )
        disposal_group = next(
            (group for group in center_pending["groups"] if group["type"] == "disposals"), None
        )
        ensure(disposal_group is not None, f"提醒中心缺少 disposals 分组：{center_pending}")
        pending_item = next(
            (item for item in disposal_group["items"] if item["id"] == disposal["id"]), None
        )
        ensure(pending_item is not None, "提醒中心未包含刚提交的处置单")
        ensure(
            pending_item.get("requestedByName"),
            f"提醒中心处置单缺少申请人姓名：{pending_item}",
        )

        t.step(
            "申请人自审被拒绝",
            "POST",
            f"{API}/disposals/{disposal['id']}/approve",
            403,
            token=admin,
            json_body={"comment": "self"},
        )
        t.step(
            "审批人批准",
            "POST",
            f"{API}/disposals/{disposal['id']}/approve",
            200,
            token=approver_token,
            json_body={"comment": "V31 通过"},
        )
        t.step(
            "完成处置",
            "POST",
            f"{API}/disposals/{disposal['id']}/complete",
            200,
            token=admin,
            json_body={"method": "recycle", "residualValue": 120.5, "note": "V31 验收"},
        )
        scrapped = t.step("处置后资产详情", "GET", f"{API}/assets/{scrap_asset['id']}", 200, token=admin)
        ensure(scrapped["status"] == "scrapped", f"处置完成后应报废：{scrapped['status']}")
        ensure(scrapped.get("scrapped_at"), "报废资产缺少 scrapped_at")
        t.step(
            "已报废资产不可再改状态",
            "PUT",
            f"{API}/assets/{scrap_asset['id']}",
            400,
            token=admin,
            json_body={"status": "idle"},
        )

        # ------------------------------------------------------------ 折旧快照
        period = date.today().strftime("%Y-%m")
        snapshot = t.step(
            "生成折旧快照",
            "POST",
            f"{API}/depreciation/snapshots",
            {200, 201},
            token=admin,
            json_body={"period": period},
        )
        ensure(snapshot["count"] > 0, f"快照数量异常：{snapshot}")
        t.step(
            "折旧快照列表",
            "GET",
            f"{API}/depreciation/snapshots?period={period}&page=1&page_size=10",
            200,
            token=admin,
        )
        _, csv_raw, csv_headers = t.raw(
            "折旧快照导出",
            "GET",
            f"{API}/depreciation/snapshots/export?period={period}",
            200,
            token=admin,
        )
        ensure(csv_raw.startswith("\ufeff".encode()), "CSV 缺少 UTF-8 BOM")
        ensure("期间" in csv_raw.decode("utf-8-sig"), "CSV 表头异常")

        # ------------------------------------------------- 采购按数量入库
        pr = t.step(
            "创建采购申请（数量 3）",
            "POST",
            f"{API}/purchase-requests",
            201,
            token=admin,
            json_body={
                "title": f"V31-采购-{ts}",
                "category_id": category["id"],
                "quantity": 3,
                "estimated_price": "1200.00",
            },
        )
        submitted = t.step(
            "提交审批", "POST", f"{API}/purchase-requests/{pr['id']}/submit", 200, token=admin
        )
        instance_id = submitted["approval_instance"]["id"]
        t.step(
            "审批人通过",
            "POST",
            f"{API}/approval-instances/{instance_id}/approve",
            200,
            token=approver_token,
            json_body={"comment": "V31 通过"},
        )
        purchased = t.step(
            "采购入库",
            "POST",
            f"{API}/purchase-requests/{pr['id']}/purchase",
            200,
            token=admin,
            json_body={"actual_price": "1100.00"},
        )
        assets_created = purchased.get("assets")
        ensure(isinstance(assets_created, list), f"入库响应应返回 assets 数组：{purchased}")
        ensure(len(assets_created) == 3, f"数量 3 应生成 3 条资产，实际 {len(assets_created)}")
        # 入库响应里的资产是摘要（无外键字段），外键回指通过详情接口核对
        detail = t.step(
            "入库资产详情", "GET", f"{API}/assets/{assets_created[0]['id']}", 200, token=admin
        )
        ensure(
            detail.get("purchase_request_id") == pr["id"],
            f"入库资产缺少 purchase_request_id 回指：{detail.get('purchase_request_id')}",
        )
        linked = t.step(
            "采购单关联资产",
            "GET",
            f"{API}/purchase-requests/{pr['id']}/assets",
            200,
            token=admin,
        )
        ensure(len(linked) == 3, f"关联资产数量应为 3：{linked}")

        # ------------------------------------------------------------ 通知
        settings = t.step("通知设置", "GET", f"{API}/notifications/settings", 200, token=admin)
        ensure(isinstance(settings.get("events"), list), "events 必须是数组")
        ensure(
            all("key" in item and "label" in item for item in settings["events"]),
            f"events 结构异常：{settings['events'][:2]}",
        )
        ensure("passwordConfigured" in settings, "缺少 passwordConfigured")
        ensure("password" not in json.dumps(settings).lower().replace("passwordconfigured", ""),
               "通知设置不应回显密码")

        updated = t.step(
            "更新通知设置",
            "PUT",
            f"{API}/notifications/settings",
            200,
            token=admin,
            json_body={
                "enabled": True,
                "smtpHost": "127.0.0.1",
                "smtpPort": 2525,
                "smtpFrom": "itasset@example.com",
                "events": [{"key": item["key"], "enabled": True} for item in settings["events"]],
            },
        )
        ensure(updated["smtpHost"] == "127.0.0.1", f"SMTP 主机未保存：{updated}")

        test_mail = t.step(
            "发送测试邮件（SMTP 未配置真实账号，预期不入队成功）",
            "POST",
            f"{API}/notifications/test",
            {200, 201},
            token=admin,
            json_body={"to": "v31@example.com"},
        )
        ensure("queued" in test_mail, f"测试邮件响应异常：{test_mail}")

        outbox = t.step(
            "发件箱", "GET", f"{API}/notifications/outbox?page=1&page_size=10", 200, token=admin
        )
        ensure(outbox["total"] >= 1, f"发件箱为空：{outbox}")

        templates = t.step("邮件模板", "GET", f"{API}/notifications/templates", 200, token=admin)
        ensure(templates["items"], "模板列表为空")

        t.step(
            "生成日报",
            "POST",
            f"{API}/notifications/digest",
            {200, 201},
            token=admin,
            json_body={"type": "daily"},
        )

        # ------------------------------------------------- 提醒中心 / 搜索
        center = t.step("提醒中心", "GET", f"{API}/reminders/center", 200, token=admin)
        ensure(isinstance(center.get("groups"), list), f"groups 必须是数组：{center}")
        ensure(center.get("summary"), f"缺少 summary：{center}")

        results = t.step("全局搜索", "GET", f"{API}/search?q=V31", 200, token=admin)
        ensure(isinstance(results, list), f"搜索结果应为数组：{results}")
        ensure(
            all("type" in group and "items" in group for group in results),
            f"搜索分组结构异常：{results[:1]}",
        )

        # ------------------------------------------------------------ AI
        examples = t.step("AI 示例问题", "GET", f"{API}/ai/examples", 200, token=admin)
        ensure(isinstance(examples, list) and examples, f"示例为空：{examples}")

        suggestions = t.step("AI 建议", "GET", f"{API}/ai/suggestions", 200, token=admin)
        ensure(isinstance(suggestions, list), f"建议应为数组：{suggestions}")
        # 建议卡的跳转目标必须是前端真实存在的路由，否则「去处理」会落到 404
        known_paths = {
            "/assets", "/reminders", "/asset-transfers", "/approvals",
            "/stocktakes", "/disposals", "/purchases", "/maintenance",
        }
        for card in suggestions:
            path = (card.get("action") or {}).get("params", {}).get("path")
            ensure(
                path in known_paths,
                f"建议卡跳转路径不在前端路由表里：{card.get('key')} → {path}",
            )

        # 数据质量筛选（AI 建议卡跳转用）
        missing_serial = t.step(
            "按缺失字段筛选资产",
            "GET",
            f"{API}/assets?missing=serialNumber&page=1&page_size=50",
            200,
            token=admin,
        )
        ensure(
            all(not item.get("serial_number") for item in missing_serial["items"]),
            f"missing=serialNumber 返回了带序列号的资产：{missing_serial['items'][:2]}",
        )
        t.step(
            "未知缺失字段被拒绝",
            "GET",
            f"{API}/assets?missing=bogus",
            422,
            token=admin,
        )
        idle = t.step(
            "按闲置天数筛选资产",
            "GET",
            f"{API}/assets?idle_days=1&page=1&page_size=50",
            200,
            token=admin,
        )
        ensure(
            all(item["status"] == "idle" for item in idle["items"]),
            f"idle_days 返回了非闲置资产：{idle['items'][:2]}",
        )

        answer = t.step(
            "AI 语义问答",
            "POST",
            f"{API}/ai/ask",
            200,
            token=admin,
            json_body={"question": "一共有多少资产？"},
        )
        ensure(answer.get("answer"), f"AI 回答为空：{answer}")
        ensure(answer.get("source") in ("rule", "llm"), f"source 异常：{answer.get('source')}")
        for column in answer.get("columns", []):
            ensure("key" in column and "label" in column, f"列结构异常：{column}")
            ensure("_" not in column["key"], f"列键必须是 camelCase：{column['key']}")
        for row in answer.get("rows", [])[:5]:
            for key in row:
                ensure("_" not in key, f"行键必须是 camelCase：{key}")
        if answer.get("columns") and answer.get("rows"):
            column_keys = {column["key"] for column in answer["columns"]}
            row_keys = set(answer["rows"][0])
            ensure(
                column_keys == row_keys,
                f"列键与行键必须一致：columns={sorted(column_keys)} rows={sorted(row_keys)}",
            )

        csv_payload = (
            "资产名称,资产编号,分类,状态,购入日期,购入价格\n"
            f"V31-导入A-{ts},V31-IMP-{ts}-1,办公设备,闲置,2026-02-01,3200.00\n"
            f"V31-导入B-{ts},V31-IMP-{ts}-2,办公设备,使用中,2026-02-02,1800.50\n"
        ).encode("utf-8-sig")
        analysis = t.upload(
            "AI 导入整形分析",
            f"{API}/ai/import/analyze",
            admin,
            "assets.csv",
            csv_payload,
            "text/csv",
            expected=200,
        )
        ensure(analysis and analysis.get("analysisId"), f"分析结果缺少 analysisId：{analysis}")
        ensure(isinstance(analysis.get("mapping"), dict), f"mapping 应为对象：{analysis}")
        ensure(analysis.get("rows"), f"分析结果没有数据行：{analysis}")
        for row in analysis["rows"][:2]:
            for key in list(row.get("values", {})) + list(row.get("normalized", {})):
                ensure("_" not in key, f"行数据键必须是 camelCase：{key}")

        committed = t.step(
            "AI 导入提交",
            "POST",
            f"{API}/ai/import/commit",
            200,
            token=admin,
            json_body={"analysisId": analysis["analysisId"], "onlyValid": True},
        )
        ensure("created" in committed, f"导入提交响应异常：{committed}")

        plan = t.step(
            "AI 导出方案",
            "POST",
            f"{API}/ai/export/plan",
            200,
            token=admin,
            json_body={"instruction": "导出所有闲置资产，包含资产编号和价格"},
        )
        ensure("fields" in plan and "format" in plan, f"导出方案结构异常：{plan}")

        ai_config = t.step("AI 配置", "GET", f"{API}/ai/config", 200, token=admin)
        ensure("hasApiKey" in ai_config, f"AI 配置缺少 hasApiKey：{ai_config}")
        ensure("ready" in ai_config, f"AI 配置缺少 ready：{ai_config}")
        ensure(
            isinstance(ai_config["enabled"], bool) and isinstance(ai_config["ready"], bool),
            f"AI 配置 enabled/ready 必须是布尔：{ai_config}",
        )
        t.step(
            "AI 配置不接受密钥写入",
            "PUT",
            f"{API}/ai/config",
            {200, 422},
            token=admin,
            json_body={"enabled": False},
        )
        t.step(
            "写入 apiKey 被拒绝",
            "PUT",
            f"{API}/ai/config",
            422,
            token=admin,
            json_body={"apiKey": "should-not-be-accepted"},
        )

        # 收尾：通知设置允许把 SMTP 文本字段显式清空
        cleared_settings = t.step(
            "通知设置可清空 SMTP 主机",
            "PUT",
            f"{API}/notifications/settings",
            200,
            token=admin,
            json_body={"smtpHost": None, "smtpFromName": None},
        )
        ensure(
            cleared_settings.get("smtpHost") is None,
            f"SMTP 主机未被清空：{cleared_settings.get('smtpHost')}",
        )
        ensure(
            cleared_settings.get("smtpPort") == 2525,
            f"未在请求中出现的字段不应被改动：{cleared_settings.get('smtpPort')}",
        )

    except SmokeError as exc:
        print(f"\n✗ 失败：{exc}", file=sys.stderr)
        return 1

    print(f"\n全部 {t.passed} 项 v3.1 检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
