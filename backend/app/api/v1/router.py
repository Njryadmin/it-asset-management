from fastapi import APIRouter

from app.api.v1.endpoints import (
    ai,
    approvals,
    asset_status,
    asset_transfers,
    assets,
    attachments,
    audit_logs,
    auth,
    categories,
    dashboard,
    departments,
    depreciation,
    disposals,
    maintenance,
    notifications,
    purchases,
    reminders,
    reports,
    roles,
    search,
    settings,
    stocktakes,
    suppliers,
    users,
)

api_router = APIRouter()

api_router.include_router(auth.router)
api_router.include_router(users.router)
api_router.include_router(roles.router)
api_router.include_router(categories.router)
api_router.include_router(suppliers.router)
api_router.include_router(departments.router)
api_router.include_router(assets.router)
api_router.include_router(purchases.router)
api_router.include_router(dashboard.router)
api_router.include_router(settings.router)
api_router.include_router(audit_logs.router)
api_router.include_router(approvals.router, tags=["审批管理"])
api_router.include_router(approvals.approval_flows_router, tags=["审批流程"])
api_router.include_router(reports.router, tags=["报表"])
api_router.include_router(maintenance.router)
api_router.include_router(asset_transfers.router, tags=["资产转移"])
api_router.include_router(reminders.router, tags=["提醒"])
api_router.include_router(depreciation.router, tags=["资产折旧"])

# ---------- v3.1 生命周期 ----------
api_router.include_router(asset_status.router, tags=["资产状态"])
# 附件路由自带两种路径前缀（/assets/{id}/attachments 与 /attachments/{id}），不额外加 prefix
api_router.include_router(attachments.router, tags=["资产附件"])
api_router.include_router(disposals.router, tags=["报废处置"])
api_router.include_router(stocktakes.router, tags=["资产盘点"])

# ---------- v3.1 通知 / 检索 / 智能助手 ----------
api_router.include_router(notifications.router, tags=["通知"])
api_router.include_router(search.router, tags=["检索"])
api_router.include_router(ai.router, tags=["智能助手"])
