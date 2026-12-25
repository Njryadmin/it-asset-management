import request, { downloadFile } from './request'

/**
 * v3.1 生命周期模块的 API 客户端。
 *
 * 约定：响应经 `request.ts` 的拦截器后，键统一为 camelCase；
 * 请求体写 camelCase 即可（请求拦截器会转成 snake_case，后端 `populate_by_name` 两种都收）。
 */

// ───────────────────────── 资产状态机 ─────────────────────────

export interface StatusTransition {
  from: string
  to: string[]
}

export interface StatusLabel {
  value: string
  label: string
}

export const assetStatusApi = {
  /** GET /asset-status/transitions — 允许的状态流转与中文标签（任意登录用户） */
  getTransitions() {
    return request.get<{ transitions: StatusTransition[]; labels: StatusLabel[] }>(
      '/asset-status/transitions'
    )
  }
}

// ───────────────────────── 资产附件 ─────────────────────────

export type AttachmentKind = 'invoice' | 'contract' | 'warranty' | 'photo' | 'other'

export const ATTACHMENT_KIND_LABELS: Record<AttachmentKind, string> = {
  invoice: '发票',
  contract: '合同',
  warranty: '保修凭证',
  photo: '照片',
  other: '其他'
}

export interface AssetAttachmentItem {
  id: number
  assetId: number
  kind: AttachmentKind | string
  originalName: string
  contentType: string
  sizeBytes: number
  createdAt: string | null
  uploadedBy: number | null
}

export const attachmentsApi = {
  /** GET /assets/{assetId}/attachments */
  list(assetId: number) {
    return request.get<{ total: number; items: AssetAttachmentItem[] }>(
      `/assets/${assetId}/attachments`
    )
  },

  /** POST /assets/{assetId}/attachments — multipart：file + kind */
  upload(assetId: number, file: File, kind: AttachmentKind = 'other') {
    const formData = new FormData()
    formData.append('file', file)
    formData.append('kind', kind)
    return request.post<AssetAttachmentItem>(`/assets/${assetId}/attachments`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 120000
    })
  },

  /** GET /attachments/{id}/download — 经鉴权接口下载，文件名用原始名 */
  download(id: number, filename?: string) {
    return downloadFile(`/attachments/${id}/download`, undefined, filename)
  },

  /** DELETE /attachments/{id} */
  remove(id: number) {
    return request.delete<{ message: string }>(`/attachments/${id}`)
  }
}

// ───────────────────────── 报废处置 ─────────────────────────

export type DisposalStatus = 'pending' | 'approved' | 'rejected' | 'completed'
export type DisposalMethod = 'sale' | 'donation' | 'destruction' | 'recycle' | 'return_to_vendor'

export const DISPOSAL_STATUS_LABELS: Record<DisposalStatus, string> = {
  pending: '待审批',
  approved: '已批准',
  rejected: '已驳回',
  completed: '已处置'
}

export const DISPOSAL_METHOD_LABELS: Record<DisposalMethod, string> = {
  sale: '出售',
  donation: '捐赠',
  destruction: '销毁',
  recycle: '回收',
  return_to_vendor: '退回供应商'
}

export interface DisposalItem {
  id: number
  assetId: number
  assetName: string | null
  assetCode: string | null
  status: DisposalStatus | string
  reason: string
  method: DisposalMethod | string | null
  residualValue: number | null
  requestedBy: number
  requesterName: string | null
  approvedBy: number | null
  approverName: string | null
  approvedAt: string | null
  approverComment: string | null
  disposedAt: string | null
  note: string | null
  createdAt: string | null
  updatedAt: string | null
}

export interface DisposalCreatePayload {
  assetId: number
  reason: string
  method?: DisposalMethod
  residualValue?: number | null
  note?: string
}

export interface DisposalCompletePayload {
  method: DisposalMethod
  residualValue?: number | null
  disposedAt?: string
  note?: string
}

export const disposalsApi = {
  list(params?: { status?: string; page?: number; pageSize?: number }) {
    return request.get<{ total: number; items: DisposalItem[] }>('/disposals', { params })
  },
  get(id: number) {
    return request.get<DisposalItem>(`/disposals/${id}`)
  },
  create(payload: DisposalCreatePayload) {
    return request.post<DisposalItem>('/disposals', payload)
  },
  approve(id: number, comment?: string) {
    return request.post<DisposalItem>(`/disposals/${id}/approve`, { comment })
  },
  /** 驳回必须填原因 */
  reject(id: number, comment: string) {
    return request.post<DisposalItem>(`/disposals/${id}/reject`, { comment })
  },
  /** 处置完成时资产状态才会变为「已报废」 */
  complete(id: number, payload: DisposalCompletePayload) {
    return request.post<DisposalItem>(`/disposals/${id}/complete`, payload)
  }
}

// ───────────────────────── 资产盘点 ─────────────────────────

export type StocktakeStatus = 'draft' | 'in_progress' | 'completed' | 'cancelled'
export type StocktakeScopeType = 'all' | 'department' | 'category'
export type StocktakeResult = 'pending' | 'match' | 'missing' | 'moved'

export const STOCKTAKE_STATUS_LABELS: Record<StocktakeStatus, string> = {
  draft: '草稿',
  in_progress: '盘点中',
  completed: '已完成',
  cancelled: '已取消'
}

export const STOCKTAKE_SCOPE_LABELS: Record<StocktakeScopeType, string> = {
  all: '全部资产',
  department: '按部门',
  category: '按分类'
}

export const STOCKTAKE_RESULT_LABELS: Record<StocktakeResult, string> = {
  pending: '未盘点',
  match: '账实相符',
  missing: '盘亏',
  moved: '位置不符'
}

export interface StocktakeStats {
  total: number
  pending: number
  match: number
  missing: number
  moved: number
}

export interface StocktakeItem {
  id: number
  code: string
  name: string
  scopeType: StocktakeScopeType | string
  scopeId: number | null
  /** 范围对象显示名（部门名/分类名）；all 或对象已删除时为 null */
  scopeName?: string | null
  status: StocktakeStatus | string
  note: string | null
  itemCount: number
  createdBy: number | null
  creatorName: string | null
  startedAt: string | null
  completedAt: string | null
  createdAt: string | null
  stats: StocktakeStats | null
}

export interface StocktakeLine {
  id: number
  stocktakeId: number
  assetId: number
  assetName: string | null
  assetCode: string | null
  expectedStatus: string | null
  expectedDepartmentId: number | null
  expectedDepartmentName: string | null
  expectedUserId: number | null
  expectedUserName: string | null
  actualStatus: string | null
  actualDepartmentId: number | null
  actualDepartmentName: string | null
  actualUserId: number | null
  actualUserName: string | null
  result: StocktakeResult | string
  note: string | null
  checkedBy: number | null
  checkedByName: string | null
  checkedAt: string | null
}

export interface StocktakeCreatePayload {
  name: string
  scopeType?: StocktakeScopeType
  scopeId?: number | null
  note?: string
}

export interface StocktakeLineUpdatePayload {
  result: Exclude<StocktakeResult, 'pending'>
  /** 显式传 null 表示清空该实盘字段；不传表示保持原值 */
  actualStatus?: string | null
  actualDepartmentId?: number | null
  actualUserId?: number | null
  note?: string | null
}

export const stocktakesApi = {
  list(params?: { status?: string; page?: number; pageSize?: number }) {
    return request.get<{ total: number; items: StocktakeItem[] }>('/stocktakes', { params })
  },
  get(id: number) {
    return request.get<StocktakeItem>(`/stocktakes/${id}`)
  },
  create(payload: StocktakeCreatePayload) {
    return request.post<StocktakeItem>('/stocktakes', payload)
  },
  listItems(id: number, params?: { result?: string; page?: number; pageSize?: number }) {
    return request.get<{ total: number; items: StocktakeLine[] }>(`/stocktakes/${id}/items`, { params })
  },
  updateItem(id: number, itemId: number, payload: StocktakeLineUpdatePayload) {
    return request.put<StocktakeLine>(`/stocktakes/${id}/items/${itemId}`, payload)
  },
  start(id: number) {
    return request.post<StocktakeItem>(`/stocktakes/${id}/start`)
  },
  complete(id: number) {
    return request.post<StocktakeItem>(`/stocktakes/${id}/complete`)
  },
  cancel(id: number) {
    return request.post<StocktakeItem>(`/stocktakes/${id}/cancel`)
  }
}

// ───────────────────────── 逾期未归还 ─────────────────────────

export interface OverdueTransferItem {
  id: number
  assetId: number
  assetCode: string
  assetName: string
  userId: number | null
  userName: string | null
  expectedReturnDate: string
  daysOverdue: number
}

export const overdueApi = {
  list(params?: { page?: number; pageSize?: number }) {
    return request.get<{ total: number; items: OverdueTransferItem[] }>('/asset-transfers/overdue', {
      params
    })
  }
}

// ───────────────────────── 采购 → 资产 ─────────────────────────

export interface PurchaseAssetSummary {
  id: number
  name: string
  assetCode: string
  status: string
  purchaseDate: string | null
  purchasePrice: number | null
}

export const purchaseAssetsApi = {
  /** 该采购申请入库后生成的资产（遵守采购可见范围） */
  list(requestId: number) {
    return request.get<PurchaseAssetSummary[]>(`/purchase-requests/${requestId}/assets`)
  }
}

// ───────────────────────── 折旧快照 ─────────────────────────

export interface DepreciationSnapshotItem {
  id: number
  assetId: number
  assetCode: string
  assetName: string
  period: string
  purchasePrice: number | null
  accumulated: number
  bookValue: number
  method: string | null
  years: number | null
  salvageRate: number | null
  computedAt: string | null
}

export const depreciationSnapshotsApi = {
  /** POST /depreciation/snapshots — 冻结某一期间（YYYY-MM）的折旧结果 */
  create(period: string) {
    return request.post<{ period: string; count: number; totalBookValue: number }>(
      '/depreciation/snapshots',
      { period }
    )
  },
  list(params?: { period?: string; page?: number; pageSize?: number }) {
    return request.get<{ total: number; items: DepreciationSnapshotItem[] }>(
      '/depreciation/snapshots',
      { params }
    )
  },
  exportCsv(period?: string) {
    return downloadFile(
      '/depreciation/snapshots/export',
      period ? { period } : undefined,
      `depreciation_snapshots_${period || 'all'}.csv`
    )
  }
}
