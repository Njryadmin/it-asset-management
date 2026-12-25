import request from './request'

export interface WarrantyExpiringItem {
  id: number
  name: string
  assetCode: string
  warrantyExpireDate: string
  daysRemaining: number | null
  status: string
}

export interface MaintenanceDueItem {
  id: number
  name: string
  assetCode: string
  maintenanceType: string
  nextMaintenanceDate: string
  daysRemaining: number | null
  lastMaintenanceDate: string | null
  lastMaintenanceVendor: string | null
}

export interface ReminderSummary {
  warrantyExpiring7Days: number
  warrantyExpiring30Days: number
  maintenanceDue30Days: number
}

export const remindersApi = {
  getSummary() {
    return request.get<ReminderSummary>('/reminders/summary')
  },

  getWarrantyExpiring(days: number = 30) {
    return request.get<{ total: number; items: WarrantyExpiringItem[] }>('/reminders/warranty-expiring', { params: { days } })
  },

  getMaintenanceDue(days: number = 30) {
    return request.get<{ total: number; items: MaintenanceDueItem[] }>('/reminders/maintenance-due', { params: { days } })
  },

  /**
   * GET /reminders/center — 提醒中心。
   *
   * 一次返回 7 个分组的数量与明细（每组最多 20 条，`truncated` 标记是否被截断）。
   * 分组类型放在 `type` 值里（warranty / maintenance / approvals / disposals /
   * stocktakes / overdueReturns / idle），无权限或表未创建的分组返回空数组而不是 403。
   * 各分组的 item 字段见 backend/app/api/v1/endpoints/reminders.py 的 `/center`。
   */
  getCenter() {
    return request.get<ReminderCenter>('/reminders/center')
  }
}

export interface ReminderCenterSummary {
  warranty7: number
  warranty30: number
  maintenance30: number
  approvalsPending: number
  disposalsPending: number
  stocktakeDiffs: number
  overdueReturns: number
  idleOver90: number
}

export type ReminderGroupType =
  | 'warranty'
  | 'maintenance'
  | 'approvals'
  | 'disposals'
  | 'stocktakes'
  | 'overdueReturns'
  | 'idle'

export interface ReminderGroup {
  type: ReminderGroupType | string
  items: Array<Record<string, any>>
  total: number
  truncated: boolean
}

export interface ReminderCenter {
  summary: ReminderCenterSummary
  groups: ReminderGroup[]
}
