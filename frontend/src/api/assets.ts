import request, { downloadFile } from './request'
import type { ApiResponse, Asset, AssetForm } from '@/types'

/** CamelCase shape (the response interceptor converts snake_case keys) */
export interface MaintenanceLog {
  id: number
  assetId: number
  maintenanceType: string
  maintenanceDate: string
  vendor?: string | null
  cost?: number | null
  description?: string | null
  nextMaintenanceDate?: string | null
  createdBy?: number | null
  createdAt?: string | null
  assetName?: string | null
}

export interface MaintenanceLogForm {
  asset_id: number
  maintenance_type: string
  maintenance_date: string
  vendor?: string | null
  cost?: number | null
  description?: string | null
  next_maintenance_date?: string | null
}

export interface MaintenanceLogQuery {
  asset_id?: number
  maintenance_type?: string
  start_date?: string
  end_date?: string
  page?: number
  page_size?: number
}

export interface AssetListQuery {
  keyword?: string
  category_id?: number
  status?: string
  department_id?: number
  region?: string
  /** 按使用人过滤（后端 v3.1 支持，仍受数据范围限制） */
  assigned_to?: number
  page?: number
  page_size?: number
}

export const assetsApi = {
  list(params?: AssetListQuery) {
    return request.get<ApiResponse<Asset>>('/assets', { params })
  },

  getStats() {
    return request.get('/assets/stats')
  },

  get(id: number) {
    return request.get<Asset>(`/assets/${id}`)
  },

  create(data: AssetForm) {
    return request.post<Asset>('/assets', data)
  },

  update(id: number, data: Partial<AssetForm>) {
    return request.put<Asset>(`/assets/${id}`, data)
  },

  delete(id: number) {
    return request.delete(`/assets/${id}`)
  },

  exportFile(params?: {
    keyword?: string;
    category_id?: number;
    status?: string;
    department_id?: number;
    region?: string;
    assigned_to?: number;
  }, filename?: string) {
    return downloadFile('/assets/export', params, filename)
  },

  /** POST /assets/batch-delete — body { asset_ids: number[] } (max 500 ids) */
  batchDelete(assetIds: number[]) {
    return request.post('/assets/batch-delete', { asset_ids: assetIds })
  },

  batchTransfer(data: {
    asset_ids: number[]
    to_department_id?: number
    to_user_id?: number
    reason?: string
  }) {
    return request.post('/assets/batch-transfer', data)
  }
}

export const maintenanceApi = {
  list(params: MaintenanceLogQuery) {
    return request.get<ApiResponse<MaintenanceLog>>('/asset-maintenance-logs', { params })
  },
  create(data: MaintenanceLogForm) {
    return request.post('/asset-maintenance-logs', data)
  },
  update(id: number, data: Partial<MaintenanceLogForm>) {
    return request.put(`/asset-maintenance-logs/${id}`, data)
  },
  delete(id: number) {
    return request.delete(`/asset-maintenance-logs/${id}`)
  },
}

// 资产附件客户端已迁移到 `@/api/lifecycle`（attachmentsApi / AssetAttachmentItem）：
// 旧路径 /asset-attachments 在 v3.1 已不存在，保留只会误导调用方。
