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

export interface AssetAttachment {
  id: number
  assetId: number
  fileName: string
  fileType: string | null
  fileSize: number | null
  createdAt: string
}

export const assetsApi = {
  list(params?: {
    keyword?: string;
    category_id?: number;
    status?: string;
    department_id?: number;
    region?: string;
    page?: number;
    page_size?: number
  }) {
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

/** Asset attachments — always routed through the shared axios instance (auth header + errors) */
export const attachmentsApi = {
  uploadUrl: '/api/v1/asset-attachments/upload',

  list(assetId: number) {
    return request.get<ApiResponse<AssetAttachment>>('/asset-attachments', {
      params: { asset_id: assetId }
    })
  },

  download(id: number) {
    return request.get<Blob>(`/asset-attachments/${id}/download`, { responseType: 'blob' })
  },

  remove(id: number) {
    return request.delete(`/asset-attachments/${id}`)
  }
}
