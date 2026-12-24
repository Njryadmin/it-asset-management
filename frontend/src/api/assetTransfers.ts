import request from './request'
import type { ApiResponse } from '@/types'

/** 领用(assign) / 调拨(transfer) / 归还(revoke) */
export type TransferType = 'assign' | 'transfer' | 'revoke'

export const TRANSFER_TYPE_LABELS: Record<TransferType, string> = {
  assign: '领用',
  transfer: '调拨',
  revoke: '归还'
}

export interface AssetTransferLogItem {
  id: number
  assetId: number
  assetName: string | null
  fromUserId: number | null
  fromUserName: string | null
  toUserId: number | null
  toUserName: string | null
  fromDepartmentId: number | null
  fromDepartmentName: string | null
  toDepartmentId: number | null
  toDepartmentName: string | null
  transferType: TransferType | string
  reason: string | null
  operatorId: number
  operatorName: string | null
  createdAt: string
  /** 领用时登记的预计归还日（仅 assign 有值） */
  expectedReturnDate: string | null
  /** 实际归还时间；归还(revoke)后回填 */
  returnedAt: string | null
}

export interface TransferRequest {
  asset_id: number
  to_user_id?: number
  to_department_id?: number
  /**
   * 不传时按旧语义处理为普通调拨（状态不变）。
   * assign → 资产变为「使用中」并记录 assigned_at；revoke → 资产回到「闲置」并关闭未归还的领用记录。
   */
  transfer_type?: TransferType
  /** 仅领用(assign)有效 */
  expected_return_date?: string
  reason?: string
}

export const assetTransfersApi = {
  /**
   * 创建领用 / 调拨 / 归还记录
   */
  create(params: TransferRequest) {
    return request.post<AssetTransferLogItem>('/asset-transfers', params)
  },

  /**
   * 获取资产的转移历史
   */
  getAssetHistory(assetId: number) {
    return request.get<AssetTransferLogItem[]>(`/asset-transfers/asset/${assetId}`)
  },

  /**
   * 获取转移记录列表（后端统一返回 {total, items}）
   */
  list(params?: { page?: number; page_size?: number; keyword?: string }) {
    return request.get<ApiResponse<AssetTransferLogItem>>('/asset-transfers', { params })
  },

  /**
   * 已过预计归还日、尚未归还的领用记录
   */
  listOverdue(params?: { page?: number; pageSize?: number }) {
    return request.get<{
      total: number
      items: Array<{
        id: number
        assetId: number
        assetCode: string
        assetName: string
        userId: number | null
        userName: string | null
        expectedReturnDate: string
        daysOverdue: number
      }>
    }>('/asset-transfers/overdue', { params })
  }
}
