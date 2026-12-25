#!/usr/bin/env python3
"""端到端业务流验收测试（需要可写的真实数据库）。

覆盖：基础数据 → 资产 → 采购申请 → 提交 → 审批（含禁自审）→ 入库生成资产
→ 编号稳定性 → 审计留痕 → 部门数据范围 → 只读端点 → 登录锁定。

与 smoke_test.py 的区别：本脚本会写入数据，请在测试库或全新部署上执行。

用法：
    python scripts/flow_test.py --base-url http://127.0.0.1:8000 \
        --username admin --password '<密码>' [--cleanup]
"""
from __future__ import annotations

import argparse
import re
import sys
import time
from urllib.parse import urlencode

from smoke_test import SmokeError, call

API = "/api/v1"
TEST_PASSWORD = "Flow-Test-Passw0rd!"
ASSET_CODE_RE = re.compile(r"^[A-Z]+-\d{6}-\d{6}$")


def ensure(condition: bool, message: str) -> None:
    if not condition:
        raise SmokeError(message)


class Flow:
    def __init__(self, base_url: str) -> None:
        self.base = base_url.rstrip("/")
        self.passed = 0
        self.created: dict[str, list[int]] = {
            "assets": [],
            "purchase_requests": [],
            "users": [],
            "categories": [],
            "departments": [],
            "suppliers": [],
        }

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

    def cleanup(self, token: str) -> None:
        print("\n清理测试数据（best effort）")
        if self.created["assets"]:
            call(
                "POST",
                f"{self.base}{API}/assets/batch-delete",
                token=token,
                json_body={"asset_ids": self.created["assets"]},
            )
        for kind, path in (
            ("purchase_requests", "purchase-requests"),
            ("users", "users"),
            ("categories", "categories"),
            ("departments", "departments"),
            ("suppliers", "suppliers"),
        ):
            for item_id in self.created[kind]:
                call("DELETE", f"{self.base}{API}/{path}/{item_id}", token=token)
        print("  清理请求已发送（被引用的记录会保留，需要时请人工删除 FLOWTEST- 前缀数据）")


def main() -> int:
    parser = argparse.ArgumentParser(description="IT 资产管理系统业务流验收测试")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password", required=True)
    parser.add_argument("--cleanup", action="store_true", help="结束后删除本脚本创建的数据")
    args = parser.parse_args()

    flow = Flow(args.base_url)
    ts = int(time.time())
    print(f"目标：{flow.base}（批次 {ts}）")

    try:
        admin = flow.login(args.username, args.password)
        print("  ✓ 管理员登录")

        # ---------- 基础数据 ----------
        category = flow.step(
            "创建分类",
            "POST",
            f"{API}/categories",
            {200, 201},
            token=admin,
            json_body={"name": f"FLOWTEST-分类-{ts}", "code": f"FLOWCAT{ts}"},
        )
        flow.created["categories"].append(category["id"])

        dept_a = flow.step(
            "创建部门 A",
            "POST",
            f"{API}/departments",
            {200, 201},
            token=admin,
            json_body={"name": f"FLOWTEST-部门A-{ts}", "code": f"FLOWDEPA{ts}"},
        )
        dept_b = flow.step(
            "创建部门 B",
            "POST",
            f"{API}/departments",
            {200, 201},
            token=admin,
            json_body={"name": f"FLOWTEST-部门B-{ts}", "code": f"FLOWDEPTB{ts}"},
        )
        flow.created["departments"].extend([dept_a["id"], dept_b["id"]])

        supplier = flow.step(
            "创建供应商",
            "POST",
            f"{API}/suppliers",
            {200, 201},
            token=admin,
            json_body={"name": f"FLOWTEST-供应商-{ts}", "code": f"FLOWSUP{ts}"},
        )
        flow.created["suppliers"].append(supplier["id"])

        # ---------- 资产 ----------
        asset_payload = {
            "name": f"FLOWTEST-资产A-{ts}",
            "asset_code": f"FLOW-{ts}-A",
            "category_id": category["id"],
            "supplier_id": supplier["id"],
            "department_id": dept_a["id"],
            "status": "idle",
            "purchase_date": "2026-01-15",
            "purchase_price": "5000.00",
            "warranty_expire_date": "2027-01-15",
            "depreciation_years": 5,
            "depreciation_method": "straight-line",
            "salvage_rate": "5.00",
        }
        asset_a = flow.step("创建资产（部门 A）", "POST", f"{API}/assets", 201, token=admin, json_body=asset_payload)
        flow.created["assets"].append(asset_a["id"])
        ensure(asset_a["purchase_price"] == 5000.0, f"金额序列化异常：{asset_a['purchase_price']}")

        flow.step(
            "重复资产编号被拒绝",
            "POST",
            f"{API}/assets",
            409,
            token=admin,
            json_body={**asset_payload, "name": "dup"},
        )
        flow.step(
            "非法资产状态返回 422",
            "POST",
            f"{API}/assets",
            422,
            token=admin,
            json_body={**asset_payload, "asset_code": f"FLOW-{ts}-BAD", "status": "flying"},
        )

        asset_b = flow.step(
            "创建资产（部门 B）",
            "POST",
            f"{API}/assets",
            201,
            token=admin,
            json_body={
                **asset_payload,
                "name": f"FLOWTEST-资产B-{ts}",
                "asset_code": f"FLOW-{ts}-B",
                "department_id": dept_b["id"],
            },
        )
        flow.created["assets"].append(asset_b["id"])

        # ---------- 审批人（admin 角色，非超管） ----------
        approver = flow.step(
            "创建审批人账号",
            "POST",
            f"{API}/users",
            201,
            token=admin,
            json_body={
                "username": f"flowtest_appr_{ts}",
                "email": f"flowtest_appr_{ts}@example.com",
                "password": TEST_PASSWORD,
                "full_name": "流程测试审批人",
            },
        )
        flow.created["users"].append(approver["id"])
        flow.step(
            "为审批人分配 admin 角色",
            "PUT",
            f"{API}/users/{approver['id']}/roles",
            200,
            token=admin,
            json_body={"assignments": [{"role_code": "admin", "scope_type": "global"}]},
        )
        approver_token = flow.login(approver["username"], TEST_PASSWORD)
        print("  ✓ 审批人登录")

        # ---------- 采购全流程 ----------
        codes: list[str] = []
        for round_no in (1, 2):
            pr = flow.step(
                f"创建采购申请 #{round_no}",
                "POST",
                f"{API}/purchase-requests",
                201,
                token=admin,
                json_body={
                    "title": f"FLOWTEST-采购-{ts}-{round_no}",
                    "category_id": category["id"],
                    "supplier_id": supplier["id"],
                    "quantity": 1,
                    "estimated_price": "1200.00",
                },
            )
            flow.created["purchase_requests"].append(pr["id"])
            ensure(pr["status"] == "draft", f"新申请应为 draft：{pr['status']}")

            flow.step(
                f"未批准直接入库被拒绝 #{round_no}",
                "POST",
                f"{API}/purchase-requests/{pr['id']}/purchase",
                400,
                token=approver_token,
                json_body={},
            )

            submitted = flow.step(
                f"提交审批 #{round_no}",
                "POST",
                f"{API}/purchase-requests/{pr['id']}/submit",
                200,
                token=admin,
            )
            ensure(
                submitted["purchase_request"]["status"] == "pending",
                f"提交后状态应为 pending：{submitted['purchase_request']['status']}",
            )
            instance_id = submitted["approval_instance"]["id"]

            flow.step(
                f"申请人自审被拒绝 #{round_no}",
                "POST",
                f"{API}/approval-instances/{instance_id}/approve",
                403,
                token=admin,
                json_body={"comment": "self"},
            )

            flow.step(
                f"审批人审批通过 #{round_no}",
                "POST",
                f"{API}/approval-instances/{instance_id}/approve",
                200,
                token=approver_token,
                json_body={"comment": "FLOWTEST 通过"},
            )
            after = flow.step(
                f"审批后采购单状态同步为 approved #{round_no}",
                "GET",
                f"{API}/purchase-requests/{pr['id']}",
                200,
                token=admin,
            )
            ensure(after["status"] == "approved", f"审批后状态未同步：{after['status']}")

            flow.step(
                f"重复审批被拒绝 #{round_no}",
                "POST",
                f"{API}/approval-instances/{instance_id}/approve",
                400,
                token=approver_token,
                json_body={},
            )

            purchased = flow.step(
                f"标记已采购并入库 #{round_no}",
                "POST",
                f"{API}/purchase-requests/{pr['id']}/purchase",
                200,
                token=approver_token,
                json_body={"actual_price": "1180.00"},
            )
            # v3.1：入库按申请数量生成 N 条资产，响应为 {"purchase_request", "assets": [...]}。
            created_assets = purchased["assets"]
            expected_qty = pr.get("quantity", 1)
            ensure(
                len(created_assets) == expected_qty,
                f"入库生成的资产数量与申请数量不一致：{len(created_assets)} != {expected_qty}",
            )
            flow.created["assets"].extend(item["id"] for item in created_assets)
            created_asset = created_assets[0]
            code = created_asset["asset_code"]
            ensure(
                bool(ASSET_CODE_RE.match(code)),
                f"自动生成的资产编号格式不符：{code}",
            )
            codes.append(code)

            if round_no == 1:
                audit = flow.step(
                    "审计日志记录提交与审批",
                    "GET",
                    f"{API}/audit-logs?biz_type=purchase_requests&biz_id={pr['id']}&page_size=50",
                    200,
                    token=admin,
                )
                actions = {item["action"] for item in audit["items"]}
                print(f"    审计动作：{sorted(actions)}")
                ensure(
                    {"SUBMIT", "APPROVE"} <= actions,
                    f"审计缺少提交/审批记录：{sorted(actions)}",
                )

        ensure(len(codes[0]) == len(codes[1]), f"编号长度不稳定：{codes}")
        ensure(codes[0] != codes[1], f"编号重复：{codes}")
        print(f"    自动编号：{codes[0]} / {codes[1]}")

        # ---------- 部门数据范围 ----------
        dept_user = flow.step(
            "创建部门负责人账号",
            "POST",
            f"{API}/users",
            201,
            token=admin,
            json_body={
                "username": f"flowtest_dept_{ts}",
                "email": f"flowtest_dept_{ts}@example.com",
                "password": TEST_PASSWORD,
                "full_name": "流程测试部门负责人",
            },
        )
        flow.created["users"].append(dept_user["id"])
        flow.step(
            "为部门负责人分配 dept_owner（限定部门 A）",
            "PUT",
            f"{API}/users/{dept_user['id']}/roles",
            200,
            token=admin,
            json_body={
                "assignments": [
                    {"role_code": "dept_owner", "scope_type": "department", "scope_id": dept_a["id"]}
                ]
            },
        )
        dept_token = flow.login(dept_user["username"], TEST_PASSWORD)
        print("  ✓ 部门负责人登录")

        visible = flow.step(
            "部门负责人查看资产（仅本部门）",
            "GET",
            f"{API}/assets?page=1&page_size=100",
            200,
            token=dept_token,
        )
        visible_ids = {item["id"] for item in visible["items"]}
        ensure(asset_a["id"] in visible_ids, "部门负责人看不到本部门资产")
        ensure(asset_b["id"] not in visible_ids, "部门负责人看到了其他部门的资产")
        for item in visible["items"]:
            ensure(
                item["department_id"] == dept_a["id"],
                f"数据范围越权：资产 {item['id']} 属于部门 {item['department_id']}",
            )

        flow.step(
            "部门负责人无权新增资产",
            "POST",
            f"{API}/assets",
            403,
            token=dept_token,
            json_body={**asset_payload, "asset_code": f"FLOW-{ts}-DENY"},
        )
        flow.step("部门负责人无权查看审计日志", "GET", f"{API}/audit-logs", 403, token=dept_token)
        # v3.1 起 dept_owner 增加 users:read（盘点登记需要选择「实盘使用人」），
        # 用户列表对部门负责人可读；写操作仍然必须 403。
        users_visible = flow.step(
            "部门负责人可查看用户列表（v3.1 起）", "GET", f"{API}/users", 200, token=dept_token
        )
        ensure(users_visible.get("total", 0) >= 1, "部门负责人看不到任何用户")
        flow.step(
            "部门负责人无权新建用户",
            "POST",
            f"{API}/users",
            403,
            token=dept_token,
            json_body={
                "username": f"flowtest_dept_deny_{ts}",
                "email": f"flowtest_dept_deny_{ts}@example.com",
                "password": TEST_PASSWORD,
            },
        )

        # ---------- 维保记录 ----------
        maintenance = flow.step(
            "新增维保记录",
            "POST",
            f"{API}/asset-maintenance-logs",
            {200, 201},
            token=admin,
            json_body={
                "asset_id": asset_a["id"],
                "maintenance_type": "保养",
                "maintenance_date": "2026-06-01",
                "vendor": "FLOWTEST 服务商",
                "cost": "320.50",
                "description": "FLOWTEST 维保",
                "next_maintenance_date": "2026-12-01",
            },
        )
        ensure(
            maintenance.get("asset_name") == asset_a["name"],
            f"维保记录未返回资产名称：{maintenance}",
        )

        all_logs = flow.step(
            "维保记录列表（全局）",
            "GET",
            f"{API}/asset-maintenance-logs?page=1&page_size=50",
            200,
            token=admin,
        )
        ensure(all_logs["total"] >= 1, "维保记录列表为空")

        filtered = flow.step(
            "维保记录列表（资产 + 类型 + 日期筛选）",
            "GET",
            f"{API}/asset-maintenance-logs?"
            + urlencode(
                {
                    "asset_id": asset_a["id"],
                    "maintenance_type": "保养",
                    "start_date": "2026-01-01",
                    "end_date": "2026-12-31",
                }
            ),
            200,
            token=admin,
        )
        ensure(filtered["total"] >= 1, "按条件筛选后维保记录为空")
        for item in filtered["items"]:
            ensure(item["asset_id"] == asset_a["id"], f"筛选结果越界：{item}")

        flow.step(
            "维保日期区间颠倒返回 422",
            "GET",
            f"{API}/asset-maintenance-logs?start_date=2026-12-31&end_date=2026-01-01",
            422,
            token=admin,
        )
        flow.step(
            "部门负责人看不到其他部门资产的维保记录",
            "GET",
            f"{API}/asset-maintenance-logs?asset_id={asset_b['id']}",
            404,
            token=dept_token,
        )

        # ---------- 只读端点（曾出现 500 的提醒接口在列） ----------
        for label, path in (
            ("保修到期提醒", f"{API}/reminders/warranty-expiring"),
            ("维保到期提醒", f"{API}/reminders/maintenance-due"),
            ("提醒汇总", f"{API}/reminders/summary"),
            ("资产折旧明细", f"{API}/depreciation/asset/{asset_a['id']}"),
            ("资产折旧列表", f"{API}/depreciation/list"),
            ("资产报表汇总", f"{API}/reports/assets/summary"),
            ("资产分布报表", f"{API}/reports/assets/distribution"),
            ("资产趋势报表", f"{API}/reports/assets/trend"),
            ("采购报表汇总", f"{API}/reports/purchases/summary"),
            ("资产导出模板", f"{API}/assets/template"),
            ("资产导出", f"{API}/assets/export"),
            ("分类树", f"{API}/categories/tree"),
            ("部门树", f"{API}/departments/tree"),
            ("转移记录列表", f"{API}/asset-transfers"),
            ("仪表盘", f"{API}/dashboard/stats"),
        ):
            flow.step(label, "GET", path, 200, token=admin)

        # ---------- 资产转移 ----------
        flow.step(
            "资产转移（部门 B → 部门 A）",
            "POST",
            f"{API}/asset-transfers",
            {200, 201},
            token=admin,
            json_body={
                "asset_id": asset_b["id"],
                "to_department_id": dept_a["id"],
                "reason": "FLOWTEST 转移",
            },
        )
        moved = flow.step(
            "转移后资产归属更新",
            "GET",
            f"{API}/assets/{asset_b['id']}",
            200,
            token=admin,
        )
        ensure(moved["department_id"] == dept_a["id"], f"转移未生效：{moved['department_id']}")
        history = flow.step(
            "资产转移历史",
            "GET",
            f"{API}/asset-transfers/asset/{asset_b['id']}",
            200,
            token=admin,
        )
        ensure(len(history) >= 1, "转移历史为空")

        # ---------- 登录锁定 ----------
        lock_user = flow.step(
            "创建锁定测试账号",
            "POST",
            f"{API}/users",
            201,
            token=admin,
            json_body={
                "username": f"flowtest_lock_{ts}",
                "email": f"flowtest_lock_{ts}@example.com",
                "password": TEST_PASSWORD,
            },
        )
        flow.created["users"].append(lock_user["id"])
        for attempt in range(1, 6):
            flow.step(
                f"错误密码第 {attempt} 次",
                "POST",
                f"{API}/auth/login",
                401,
                form={"username": lock_user["username"], "password": "Wrong-Passw0rd!"},
                quiet=True,
            )
        flow.step(
            "连续失败后账号被锁定",
            "POST",
            f"{API}/auth/login",
            429,
            form={"username": lock_user["username"], "password": TEST_PASSWORD},
        )
        print("  ✓ 错误密码 5 次 → 锁定（429）")

    except SmokeError as exc:
        print(f"\n✗ 失败：{exc}", file=sys.stderr)
        try:
            if args.cleanup:
                flow.cleanup(flow.login(args.username, args.password))
        except Exception:  # noqa: BLE001 - cleanup must never mask the real failure
            pass
        return 1

    if args.cleanup:
        flow.cleanup(admin)

    print(f"\n全部 {flow.passed} 项业务流检查通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
